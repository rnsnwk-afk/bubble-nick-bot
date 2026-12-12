/* Bubble Nick Mini App. Vanilla JS, no build step.
   Auth: every API call sends Telegram's signed initData; the server verifies it. */
(() => {
  'use strict';
  const tg = window.Telegram && window.Telegram.WebApp;
  const initData = (tg && tg.initData) || '';
  const $ = (s, r = document) => r.querySelector(s);
  const view = $('#view');
  const scroller = $('#scroller');
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const TABS = ['find', 'watch', 'friends', 'profile'];
  let me = null, tab = 'find', prevTab = null;
  const st = { kind: '6', arg: '', running: false, done: 0, total: 0, free: 0, result: null, error: null };

  if (tg) {
    tg.ready(); tg.expand();
    try { tg.setHeaderColor('#f5f5f5'); tg.setBackgroundColor('#f5f5f5'); } catch (_) {}
    try { tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (_) {}
  }
  const haptic = (k = 'light') => { try { tg.HapticFeedback.impactOccurred(k); } catch (_) {} };
  const notify = (k) => { try { tg.HapticFeedback.notificationOccurred(k); } catch (_) {} };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icon = (id, cls = 'ic') => `<svg class="${cls}" aria-hidden="true"><use href="#i-${id}"/></svg>`;
  const plural = (n, a, b, c) => { const m10 = n % 10, m100 = n % 100; return m10 === 1 && m100 !== 11 ? a : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? b : c; };

  async function api(path, opts = {}) {
    const res = await fetch(path, { method: opts.method || 'GET', headers: { 'X-Init-Data': initData, 'Content-Type': 'application/json' },
      body: opts.body ? JSON.stringify(opts.body) : (opts.method === 'POST' ? '{}' : undefined) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { const e = new Error(data.error || (res.status === 401 ? 'Открой приложение из бота' : 'Ошибка сети')); e.code = data.code; throw e; }
    return data;
  }
  const post = (p, b) => api(p, { method: 'POST', body: b });
  function toast(text) {
    const t = $('#toast'); t.textContent = text; t.classList.remove('is-leaving'); t.hidden = true; void t.offsetWidth; t.hidden = false;
    clearTimeout(toast.a); clearTimeout(toast.b);
    toast.a = setTimeout(() => { t.classList.add('is-leaving'); toast.b = setTimeout(() => { t.hidden = true; }, 220); }, 2400);
  }
  async function copy(text, label = 'Скопировано') {
    try { await navigator.clipboard.writeText(text); notify('success'); toast(label); } catch (_) { toast('Не удалось скопировать'); }
  }
  const quotaLine = (q) => `Осталось сегодня: <b>${q.left_today}</b> из ${q.per_day}${q.bonus ? ` · бонус <b>${q.bonus}</b>` : ''}`;

  // ---- screens ---------------------------------------------------------------------------------
  const MODES = [
    { id: '6', title: '6 символов', sub: 'красивые и читаемые', icon: 'sparkle' },
    { id: 'word', title: 'По слову', sub: 'coffee → coffeehub', icon: 'text' },
    { id: '5', title: '5 символов', sub: 'свободные и лоты Fragment', icon: 'sparkle', premium: true },
    { id: 'mask', title: 'По маске', sub: 'max** · CVCVC', icon: 'hash', premium: true },
  ];

  function gate() {
    return `<section class="band"><div class="card gate">${icon('bell')}
      <h2 class="h2">Подпишись на канал</h2>
      <p class="muted" style="margin:8px 0 16px">Это бесплатно. После подписки сразу откроется поиск свободных юзернеймов.</p>
      ${me.channel ? `<button class="btn btn--primary btn--block" id="subGo">${icon('external')}Подписаться</button>` : ''}
      <button class="btn btn--ghost btn--block" id="subCheck" style="margin-top:8px">Я подписался</button></div></section>`;
  }

  function find() {
    if (!me.subscribed) return gate();
    const q = me.quota;
    const modes = MODES.map((m) => {
      const locked = m.premium && !q.premium;
      return `<button class="mode" data-mode="${m.id}" aria-pressed="${st.kind === m.id}">
        ${m.premium ? `<span class="tag">${locked ? 'Premium' : 'PRO'}</span>` : ''}${icon(locked ? 'lock' : m.icon)}
        <span><b>${m.title}</b><small>${m.sub}</small></span></button>`;
    }).join('');
    const needArg = st.kind === 'word' || st.kind === 'mask';
    const input = needArg ? `<div class="field" style="margin-top:0"><input id="arg" value="${esc(st.arg)}" maxlength="32" autocomplete="off"
        autocapitalize="off" spellcheck="false" placeholder="${st.kind === 'word' ? 'слово, например coffee' : 'маска, например max** или CVCVC'}"></div>
        ${st.kind === 'mask' ? '<p class="muted" style="margin:0;font-size:12px"><code>*</code> любая буква · <code>C</code> согласная · <code>V</code> гласная · <code>#</code> цифра</p>' : ''}` : '';
    let results = '';
    if (st.running) {
      const w = st.total ? st.done / st.total : 0;
      results = `<div class="card stack"><div class="section-head"><b>Проверяю…</b><span class="muted">${st.done} из ${st.total || '…'}</span></div>
        <div class="bar"><i style="--w:${w}"></i></div><span class="muted" style="font-size:13px">Свободно пока: ${st.free}</span></div>`;
    } else if (st.error) {
      results = `<div class="warn">${esc(st.error)}</div>`;
    } else if (st.result) {
      const r = st.result;
      results = r.free.length ? `<span class="eyebrow">Свободны · ${esc(r.label)}</span><div class="names">${r.free.map((n) => `
        <div class="name-row"><code>@${esc(n)}</code>
          <button class="round" data-copy="${esc(n)}" aria-label="Скопировать">${icon('copy')}</button></div>`).join('')}</div>
        <p class="muted" style="margin:0;font-size:12px">Займи ник: Настройки Telegram → Изменить профиль → Имя пользователя.</p>`
        : (r.fragment && r.fragment.length
          ? `<div class="card stack"><b>Бесплатных нет</b><p class="muted" style="margin:0;font-size:13px">Короткие ники Telegram не отдаёт даром, а продаёт на аукционе Fragment. Эти доступны к покупке:</p></div>`
          : `<div class="empty"><p class="display">Всё занято</p><p class="muted">Жми «Найти ещё», подберу новые варианты.</p></div>`);
      if (r.fragment && r.fragment.length) results += `<span class="eyebrow">Можно купить на Fragment</span><div class="names">${r.fragment.map((n) => `
        <div class="name-row"><code>@${esc(n)}</code><span class="tag">Fragment</span>
          <button class="round" data-frag="${esc(n)}" aria-label="Открыть на Fragment">${icon('external')}</button></div>`).join('')}</div>`;
      if (r.failed) results += `<p class="muted" style="margin:0;font-size:12px">Не успел проверить ${r.failed}: пауза Telegram.</p>`;
    }
    return `
      <section class="band band--sky"><p class="eyebrow">Поиск юзернейма</p>
        <h1 class="display">Найди свой ник</h1>
        <p class="muted" style="margin:8px 0 0">${quotaLine(q)}</p></section>
      <section class="band stack">
        <div class="modes">${modes}</div>
        ${input}
        <button class="btn btn--primary btn--block" id="go" ${st.running ? 'disabled' : ''}>${icon('search')}${st.result ? 'Найти ещё' : 'Найти свободные'}</button>
        <div id="results" class="stack">${results}</div>
      </section>`;
  }

  function watch() {
    const rows = me.watch.map((w) => `<div class="name-row"><code>@${esc(w.name)}</code>
      <span class="muted" style="font-size:12px">${w.last_status === 'free' ? 'свободен!' : w.last_status === 'fragment' ? 'Fragment' : 'занят'}</span>
      <button class="round" data-unwatch="${esc(w.name)}" aria-label="Убрать">${icon('trash')}</button></div>`).join('');
    return `
      <section class="band band--sky"><p class="eyebrow">Слежка</p><h1 class="display">Жду, пока освободится</h1>
        <p class="muted" style="margin:8px 0 0">Напишу в чат, как только имя станет свободным. ${me.watch.length} из ${me.limits.watch}.</p></section>
      <section class="band stack">
        <div class="field" style="margin-top:0"><input id="watchName" maxlength="32" placeholder="@username" autocomplete="off" autocapitalize="off">
          <button class="btn btn--primary" id="watchAdd">${icon('plus')}</button></div>
        ${rows ? `<div class="names">${rows}</div>` : '<div class="empty"><p class="display">Пока пусто</p><p class="muted">Добавь занятое имя, за которым следить.</p></div>'}
      </section>`;
  }

  function friends() {
    const r = me.refs;
    const left = r.milestone - (r.count % r.milestone);
    return `
      <section class="band band--sky"><p class="eyebrow">Друзья</p><h1 class="display">Приглашай друзей</h1>
        <p class="muted" style="margin:8px 0 0">Друг засчитывается, когда придёт по ссылке и подпишется на канал.</p></section>
      <section class="band stack">
        <div class="card stack">
          <div class="stat"><b>${r.count}</b><span class="muted">${plural(r.count, 'друг', 'друга', 'друзей')}</span></div>
          <div class="bar"><i style="--w:${(r.count % r.milestone) / r.milestone}"></i></div>
          <span class="muted" style="font-size:13px">До ${r.days} дней Premium: ещё ${left}</span>
        </div>
        <ul class="perks"><li>${icon('sparkle')}+${r.bonus} ${plural(r.bonus, 'поиск', 'поиска', 'поисков')} тебе за каждого друга</li>
          <li>${icon('plus')}+${r.invite_bonus} ${plural(r.invite_bonus, 'поиск', 'поиска', 'поисков')} другу при входе</li>
          <li>${icon('star')}${r.days} дней Premium за каждые ${r.milestone} друзей</li></ul>
        <div class="link-box"><code>${esc(r.link)}</code><button class="round" data-copy="${esc(r.link)}" aria-label="Скопировать">${icon('copy')}</button></div>
        <button class="btn btn--primary btn--block" id="share">${icon('share')}Пригласить друга</button>
      </section>`;
  }

  function profile() {
    const q = me.quota;
    const plans = me.plans.map((p) => `<button class="pick" data-buy="${p.id}"><span><span class="pick__title">Premium · ${esc(p.title)}
      ${p.badge ? `<span class="tag">${esc(p.badge)}</span>` : ''}</span><span class="pick__spec" style="display:block">50 поисков в день, 5 символов, маски</span></span>
      <span class="pick__price">${p.stars} ⭐<small>${p.days} дн.</small></span></button>`).join('');
    const packs = me.packs.map((p) => `<button class="pick" data-buy="${p.id}"><span><span class="pick__title">${esc(p.title)}
      ${p.badge ? `<span class="tag">${esc(p.badge)}</span>` : ''}</span><span class="pick__spec" style="display:block">не сгорают</span></span>
      <span class="pick__price">${p.stars} ⭐</span></button>`).join('');
    return `
      <section class="band band--sky"><p class="eyebrow">Профиль</p><h1 class="display" style="overflow-wrap:anywhere">${esc(me.user.name)}</h1>
        <p class="muted" style="margin:8px 0 0">${q.premium ? `Premium до ${new Date(q.premium_until * 1000).toLocaleDateString('ru-RU')}` : 'Бесплатный план'} · ${quotaLine(q)}</p></section>
      <section class="band stack">
        <span class="eyebrow">Premium</span><div class="choice">${plans}</div>
        <span class="eyebrow" style="margin-top:8px">Пакеты поисков</span><div class="choice">${packs}</div>
        ${me.demo ? '<button class="btn btn--ghost btn--block" id="demoPremium">Premium на неделю (демо)</button>' : ''}
        <span class="eyebrow" style="margin-top:8px">Вопросы</span>
        <details><summary>Как проверяется ник?</summary><p class="muted">Так же, как в настройках Telegram при смене имени. Если ник показан свободным, его можно занять прямо сейчас.</p></details>
        <details><summary>Что такое бонусные поиски?</summary><p class="muted">Поиски за друзей и из пакетов. Тратятся после дневных бесплатных и не сгорают.</p></details>
        <details><summary>Почему 5-символьных так мало?</summary><p class="muted">Короткие ники почти все заняты или продаются на Fragment. Бот ищет те редкие, что ещё свободны.</p></details>
      </section>`;
  }

  // ---- render / navigation --------------------------------------------------------------------------
  function render(mode = 'screen') {
    const animate = mode !== 'none' && !reduce;
    const d = prevTab ? Math.sign(TABS.indexOf(tab) - TABS.indexOf(prevTab)) : 0;
    const y = scroller.scrollTop;
    view.className = animate ? `anim${d < 0 ? ' dir-l' : d > 0 ? ' dir-r' : ''}` : '';
    view.innerHTML = { find, watch, friends, profile }[tab]();
    if (mode === 'none') scroller.scrollTo(0, y);
    prevTab = tab;
    $('.tabs__pill').style.transform = `translateX(calc(${TABS.indexOf(tab)} * (100% + 8px)))`;
    document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === tab));
  }

  async function refresh() { me = await api('/api/me'); }

  document.addEventListener('click', async (ev) => {
    const el = ev.target.closest('button');
    if (!el || el.disabled) return;
    const ds = el.dataset;
    if (ds.tab && ds.tab !== tab) { haptic(); tab = ds.tab; scroller.scrollTo(0, 0); await refresh().catch(() => {}); return requestAnimationFrame(() => render()); }
    if (ds.mode) {
      const m = MODES.find((x) => x.id === ds.mode);
      if (m.premium && !me.quota.premium) { haptic('medium'); toast('Доступно в Premium'); tab = 'profile'; return render(); }
      if (st.kind !== ds.mode) { st.kind = ds.mode; st.arg = ''; st.result = null; st.error = null; }
      haptic(); return render('none');
    }
    if (ds.copy) return copy(ds.copy);
    if (ds.frag) { const u = `https://fragment.com/username/${encodeURIComponent(ds.frag)}`; return tg ? tg.openLink(u) : window.open(u); }
    if (ds.unwatch) { try { me.watch = (await post('/api/watch/remove', { name: ds.unwatch })).watch; render('none'); } catch (e) { toast(e.message); } return; }
    if (ds.buy) return buy(ds.buy, el);
    switch (el.id) {
      case 'go': return search();
      case 'subGo': return tg ? tg.openTelegramLink(me.channel) : window.open(me.channel);
      case 'subCheck': return subCheck(el);
      case 'watchAdd': return watchAdd();
      case 'share': return tg ? tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(me.refs.link)}&text=${encodeURIComponent('Нашёл бота, который подбирает красивые свободные юзернеймы 👇')}`) : copy(me.refs.link);
      case 'demoPremium': try { await post('/api/demo-premium'); await refresh(); notify('success'); toast('Premium включён (демо)'); render('none'); } catch (e) { toast(e.message); } return;
    }
  });

  async function subCheck(el) {
    el.disabled = true;
    try {
      const r = await post('/api/sub/check');
      if (r.subscribed) { notify('success'); await refresh(); render(); toast('Спасибо за подписку!'); }
      else { notify('error'); toast('Подписка не найдена'); el.disabled = false; }
    } catch (e) { el.disabled = false; toast(e.message); }
  }

  async function search() {
    if (st.kind === 'word' || st.kind === 'mask') {
      st.arg = ($('#arg')?.value || '').trim();
      if (!st.arg) return toast(st.kind === 'word' ? 'Напиши слово' : 'Напиши маску');
    }
    haptic('medium');
    Object.assign(st, { running: true, done: 0, total: 0, free: 0, result: null, error: null });
    render('none');
    let job;
    try { job = (await post('/api/search', { kind: st.kind, arg: st.arg })).job; }
    catch (e) {
      st.running = false;
      if (e.code === 'subscribe') { me.subscribed = false; return render(); }
      if (e.code === 'premium') { tab = 'profile'; toast(e.message); return render(); }
      st.error = e.message; return render('none');
    }
    for (;;) {
      await new Promise((r) => setTimeout(r, 1200));
      let s;
      try { s = await api(`/api/search/${job}`); } catch (_) { continue; }
      Object.assign(st, { done: s.done, total: s.total, free: s.free });
      if (s.status === 'running') { if (tab === 'find') updateProgress(); continue; }
      st.running = false;
      if (s.quota) me.quota = s.quota;
      if (s.status === 'done') { st.result = s.result; notify(s.result.free.length || (s.result.fragment || []).length ? 'success' : 'warning'); }
      else st.error = ({ limit: 'Поиски на сегодня закончились. Пригласи друга (+поиски) или загляни в Профиль за пакетом.',
        busy: `Проверка на паузе из-за лимитов Telegram. Попробуй ${s.retry_in ? `через ${Math.max(1, Math.round(s.retry_in / 60))} мин` : 'позже'}, поиск не списан.`,
        bad_mask: `Маска не подходит: ${s.detail}`, bad_word: 'Напиши слово латиницей' })[s.code] || 'Не получилось, попробуй ещё раз';
      if (tab === 'find') render('none');
      return;
    }
  }

  function updateProgress() {           // cheap in-place update while the job runs
    const box = $('#results');
    if (!box) return;
    const w = st.total ? st.done / st.total : 0;
    box.innerHTML = `<div class="card stack"><div class="section-head"><b>Проверяю…</b><span class="muted">${st.done} из ${st.total || '…'}</span></div>
      <div class="bar"><i style="--w:${w}"></i></div><span class="muted" style="font-size:13px">Свободно пока: ${st.free}</span></div>`;
  }

  async function watchAdd() {
    const name = ($('#watchName').value || '').trim().replace(/^@/, '');
    if (!name) return;
    try { me.watch = (await post('/api/watch', { name })).watch; notify('success'); toast(`Слежу за @${name}`); render('none'); }
    catch (e) { toast(e.message); }
  }

  async function buy(id, el) {
    el.disabled = true;
    try {
      const o = await post('/api/order', { item: id });
      if (!tg) { el.disabled = false; return toast('Оплата работает только в Telegram'); }
      tg.openInvoice(o.url, async (status) => {
        el.disabled = false;
        if (status !== 'paid') return status === 'failed' && toast('Оплата не прошла');
        for (let i = 0; i < 20; i++) {
          await new Promise((r) => setTimeout(r, 1500));
          const s = await api(`/api/order/${o.id}`).catch(() => ({}));
          if (s.status === 'paid') { await refresh(); notify('success'); toast('Оплачено!'); return render('none'); }
        }
      });
    } catch (e) { el.disabled = false; toast(e.message); }
  }

  (async function boot() {
    try { await refresh(); $('#brand').textContent = me.brand; render(); }
    catch (e) { view.innerHTML = `<section class="band"><div class="card stack"><b>Не получилось загрузить</b><p class="muted" style="margin:0">${esc(e.message)}</p></div></section>`; }
  })();
})();
