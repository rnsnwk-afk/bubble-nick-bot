<p align="center">
  <picture>
    <source media="(max-width: 576px)" srcset="docs/readme/compact.svg">
    <img src="docs/readme/cover.svg" width="100%" alt="Bubble Nick — Поиск свободных юзернеймов">
  </picture>
</p>

<p align="center">
  <a href="https://t.me/BubbleNickBot"><img src="docs/readme/demo-peach.svg" alt="Демо" width="105"></a> &nbsp;
  <a href="#start"><img src="docs/readme/start.svg" alt="Запуск" width="112"></a>
</p>

<p align="center"><strong>Поиск свободных красивых юзернеймов: 5–6 символов, маски, слежка, рефералы и Mini App.</strong></p>

<p align="center">
  <a href="https://github.com/rnsnwk-afk/bubble-nick-bot/actions/workflows/tests.yml"><img src="https://github.com/rnsnwk-afk/bubble-nick-bot/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?logo=telegram&logoColor=white" alt="aiogram 3">
  <img src="https://img.shields.io/badge/Telegram_Stars-F5B700?logo=telegram&logoColor=white" alt="Telegram Stars">
  <img src="https://img.shields.io/badge/Telegram-Mini_App-26A5E4?logo=telegram&logoColor=white" alt="Mini App">
  <img src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-View_and_Reference-lightgrey" alt="View and Reference License"></a>
</p>

<p align="center"><b>Попробовать:</b> <a href="https://t.me/BubbleNickBot">@BubbleNickBot</a>. Подпишись на канал из приветствия и нажми «Найти юзернейм» или открой Mini App. Бесплатно 3 поиска в день.</p>

## <a><img src="docs/readme/tag.svg" width="35" alt="" align="absmiddle"></a>Скриншоты

<p align="center"><img src="docs/screens.png" width="100%" alt="Mini App"></p>

## <a><img src="docs/readme/tag.svg" width="35" alt="" align="absmiddle"></a>Описание

Бот находит новые красивые юзернеймы, которые ещё никто не занял. Бесплатно ищет ники из 6 символов и по слову, а в Premium (Telegram Stars) — из 5 символов и по маске. Ещё умеет следить за занятыми именами и проверять имена, присланные текстом или списком.

![Баннер](bot/assets/welcome.png)

## <a><img src="docs/readme/check.svg" width="35" alt="" align="absmiddle"></a>Как проверяется (и почему так)

Bot API **не умеет** проверять, свободен ли юзернейм. Страница `t.me/имя` выглядит одинаково для свободного, зарезервированного и удалённого имени. Поэтому проверка идёт в два шага:

1. **Предварительный фильтр по `t.me/имя`, без аккаунта.** Если на странице есть канал, группа, бот или пользователь, имя занято. Бот покажет, кем именно: «канал „Pavel Durov“, 9 758 866 subscribers». Проверочный аккаунт на это не тратится.
2. **Точная проверка через MTProto `account.checkUsername`.** Её делает отдельный проверочный аккаунт, тем же способом, что Telegram при смене имени в настройках:

| Ответ | Статус |
|---|---|
| `true` | свободен |
| `false` | занят (скрытый аккаунт, бот или резерв) |
| `USERNAME_PURCHASE_AVAILABLE` | продаётся на Fragment (кнопка со ссылкой) |
| `USERNAME_INVALID` | недопустимое имя |

Формат имени (5–32 символа, латиница, цифры и `_`, начинается с буквы) проверяется ещё до очереди, без запросов.

## <a><img src="docs/readme/shield.svg" width="35" alt="" align="absmiddle"></a>Бережём проверочные аккаунты

Telegram жёстко ограничивает `checkUsername`. На тесте свежий аккаунт получил `FLOOD_WAIT` на 15 минут после 3 проверок. Поэтому:

- **Одна очередь на всех пользователей** с паузой между проверками (`CHECK_DELAY`) и приоритетами: одиночная проверка → списки → фоновая слежка.
- **Склейка и кэш.** Одинаковые имена в очереди склеиваются в один запрос, результаты кэшируются на 30 минут.
- **Пул аккаунтов.** В `CHECKER_SESSION` можно перечислить несколько сессий через запятую: если один аккаунт поймал FloodWait, проверка уходит на другой.
- **Без зависаний.** Если все аккаунты на длинной паузе, пользователь сразу видит «пауза, попробуй примерно через N минут». Проверка при этом не списывается.
- **Дневной потолок** на все аккаунты (`CHECKER_DAILY_CAP`).

Для работы на много пользователей нужно несколько запасных аккаунтов, лучше давно зарегистрированных. Свой основной аккаунт подключать не стоит.

## <a><img src="docs/readme/star.svg" width="35" alt="" align="absmiddle"></a>Возможности

- **Одно имя:** `@name`, `name` или `t.me/name`. Под ответом кнопки «Следить», «Похожие свободные», а для Fragment ещё и «Открыть на Fragment».
- **Список:** через пробел, запятую или файлом `.txt`. Бесплатно 20 имён за раз, в Premium до 100. Прогресс обновляется в одном сообщении.
- **Поиск, главная кнопка «✨ Найти юзернейм»** (`/find`):
  - **6 символов (бесплатно):** легко читаемые, слоги согласная-гласная (`bikozu`, `tetedo`), повтор слога (`lalami`), зеркальные (`navvan`);
  - **по слову (бесплатно):** coffee → coffeehub, getcoffee…, бесплатно только варианты от 6 символов;
  - **5 символов (Premium):** короткие и редкие;
  - **по маске (Premium):** `*` любая буква, `C` согласная, `V` гласная, `#` цифра, остальное как есть. Например, `max**` → maxen, `CVCVC` → lorin, `neo##` → neo27.

  Бот проверяет варианты, показывает только свободные (на ник можно нажать, чтобы скопировать) и даёт кнопку «🔄 Ещё».
- **Слежка** (`/watch name` или кнопка): фоновая перепроверка раз в 12 часов, в Premium раз в час. Как только имя освободится, бот напишет.
- **Premium (Stars):** 600 проверок в день вместо 30, списки до 100 имён, слежка за 50 именами.

<a id="start"></a>

## <a><img src="docs/readme/terminal.svg" width="35" alt="" align="absmiddle"></a>Запуск

```bash
pip install -r requirements.txt
cp .env.example .env
python tools/login.py .sessions/checker      # вход в запасной аккаунт; код вводишь сам
./run.sh
```

Без проверочной сессии бот работает в демо-режиме с примерными статусами.

## <a><img src="docs/readme/check.svg" width="35" alt="" align="absmiddle"></a>Тесты

```bash
python -m unittest -v tests.test_nick   # 17 тестов, без Telegram
```

Покрыто:
- правила имён, разбор списков, генератор;
- разбор страницы t.me;
- очередь: склейка повторов и кэш, пауза при FloodWait и повтор, переключение аккаунта в пуле;
- быстрый отказ с «попробуй через N минут», дневной потолок, приоритет одиночной проверки, экономия проверок за счёт фильтра t.me;
- атомарные лимиты, слежка, Premium.

## <a><img src="docs/readme/phone.svg" width="35" alt="" align="absmiddle"></a>Лимиты, рефералы, Mini App

- Бесплатно **3 поиска в день** (6 символов и по слову). Premium даёт 50 поисков в день, 5 символов и маски.
- Бонусные поиски (за друзей и из пакетов) тратятся после дневных и не сгорают. Если ни одно имя проверить не удалось, поиск не списывается.
- **Рефералы**: ссылка `t.me/<bot>?start=ref_<id>`. Друг засчитывается, только если он **новый** пользователь и **подписался на канал** `REQUIRED_CHANNEL` (проверка через `getChatMember`, бот должен быть админом канала). Пригласившему +1 поиск, другу +1, за каждые 20 друзей 7 дней Premium (всё настраивается: REF_BONUS, INVITE_BONUS, REF_MILESTONE, REF_MILESTONE_DAYS). Двойное начисление исключено (одна транзакция, флаг `ref_counted`).
- **Цены (Stars)**: Premium: неделя 59, месяц 179, год 1290. Пакеты: 10 поисков за 29, 30 за 69, 100 за 179.
- **Mini App**: вкладки «Найти», «Слежка», «Друзья», «Профиль». Запускай через `./run.sh`: скрипт поднимает туннель и кнопку меню «Найти ник». API проверяет подпись initData.

<details>
<summary>Баннер проекта</summary>

<p align="center"><img src="docs/banner.png" width="720" alt="Bubble Nick"></p>

</details>

---

<p align="center">
  <a href="https://t.me/cunemu"><img src="docs/readme/dm-peach.svg" alt="Написать в Telegram" width="222"></a>
</p>

[Портфолио severom](https://github.com/rnsnwk-afk) · [Лицензия](LICENSE)
