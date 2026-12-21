"""Private, opt-in practice. Progress belongs to the shared Academy service."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from fastapi import HTTPException

from services import academy_core as core

router = Router()


# (question, correct choice, distractor, reason)
PRACTICE = {
    'projects': ('6. Проекты',
        ('Хочешь помочь команде. Что проверить?', 'Роль и условия', 'Только название', 'Сверь задачи, сроки и свои навыки.'),
        ('Роль подходит. Как вступить?', 'Откликнуться и дождаться ответа', 'Поставить лайк и начать', 'Отклик не даёт места в команде. Дождись приглашения и прими его.')),
    'career': ('7. Карьера',
        ('Где искать стажировку?', 'В вакансиях', 'В личных мэтчах', 'В вакансии есть требования и условия работы.'),
        ('Что проверить перед откликом?', 'Какие данные увидит работодатель', 'Только число лайков', 'Проверь данные для передачи. Видимость в поиске настраивается отдельно.')),
    'store': ('8. Магазин',
        ('Выбираешь подписку. С чего начать?', 'Сверить цену, валюту и срок', 'Нажать оплату', 'Не путай зачёты с Telegram Stars.'),
        ('Как безопасно оплатить?', 'Проверить и подтвердить счёт', 'Перевести деньги незнакомцу', 'Проверяй итоговую сумму и получателя до подтверждения.')),
    'activity': ('9. Активность',
        ('Где узнать условия награды?', 'В заданиях', 'В настройках фото', 'Выполни условие задания и проверь, нужно ли забрать награду.'),
        ('Как поддерживать серию?', 'Выполнять условие каждый день', 'Повторять одно действие за минуту', 'Следи за ежедневным прогрессом и сроком сброса.')),
    'privacy': ('10. Приватность',
        ('Как временно уйти из поиска?', 'Проверить видимость и паузу', 'Отключить звук', 'Отключение уведомлений не скрывает анкету.'),
        ('Что делать при домогательствах?', 'Заблокировать и пожаловаться', 'Сообщить свой номер', 'Не раскрывай контакты. Укажи причину жалобы для модерации.')),
    'dating': ('Знакомства · без награды',
        ('Как выразить симпатию?', 'Поставить лайк', 'Пропустить', 'При взаимном лайке появится мэтч.'),
        ('Можно передать чужой контакт?', 'Только с разрешения', 'Да, после мэтча', 'Мэтч не означает согласия на передачу контактов.')),
}

HINTS = {
    'dating': ('Знакомства', 'Выбери режим знакомств и открой «Смотреть анкеты». Начни с общих интересов.'),
    'career': ('Карьера', 'Добавь навыки и желаемый формат работы. Проверь видимость для работодателей.'),
    'projects': ('Проекты', 'Сравни роли и условия. Отклик не означает вступление в команду.'),
    'likes': ('Лайки', 'Входящие симпатии ищи в профиле. Ответный лайк создаёт мэтч.'),
    'matches': ('Мэтчи', 'В «Моих мэтчах» ищи взаимные симпатии, а не отклики на вакансии.'),
    'chat': ('Чаты', 'Личный диалог и чат по вакансии разделены. Не отправляй коды и документы незнакомцам.'),
    'profile': ('Анкета', 'В «Моём профиле» выбери вкладку режима перед редактированием.'),
    'verify': ('Проверка', 'Подтверди студенческую почту в настройках. Код вводи только в форме проверки.'),
    'wallet': ('Зачётка', 'Проверь баланс в «Магазине и Зачётке». Повтор урока не приносит новых зачётов.'),
    'stars': ('Stars', 'Telegram Stars — отдельная валюта. Перед оплатой сверь число звёзд в счёте.'),
    'quests': ('Задания', 'Открой «Награды» в меню, проверь условия и забери доступные зачёты.'),
    'streak': ('Серия', 'Проверяй условие дня: несколько действий подряд не заменяют следующий день.'),
    'wheel': ('Колесо', 'Проверь наличие бесплатной попытки и стоимость следующего вращения. Приз случаен.'),
    'store': ('Магазин', 'Сначала проверь бесплатные подарки. Для покупки сверь цену и валюту.'),
    'premium': ('Premium', 'Проверь срок подписки в профиле. Все десять уроков однократно добавляют 10 дней.'),
    'rating': ('Рейтинг', 'В «Зале славы» сравнивай баллы рейтинга, а не баланс зачётов.'),
    'gifts': ('Подарки', 'Проверь получателя и стоимость до отправки подарка.'),
    'notifications': ('Уведомления', 'Настрой оповещения в настройках. Тихий режим не меняет видимость анкеты.'),
    'privacy': ('Приватность', 'В профиле открой «Видимость и пауза». Отдельно проверь разрешения для карьеры.'),
    'filters': ('Фильтры', 'Если анкеты закончились, расширь диапазон или сбрось лишние ограничения.'),
    'vacancies': ('Вакансии', 'Открой «Вакансии», проверь требования, формат и данные, которые передашь при отклике.'),
    'gallery': ('Галерея', 'Перед публикацией проверь фото и аудиторию. Позиция в галерее не заменяет согласие.'),
}

TOUR = {
    'welcome': 'Попробуй StudMatch без настоящих лайков, сообщений и покупок. Прогресс общий с Mini App.',
    'goals': '1. Что сейчас интереснее? Выбор для обучения не меняет видимость анкеты.',
    'swipe': '3. Учебная анкета: Саша, 21 год. Любит походы и настольные игры. Попробуй поставить учебный лайк.',
    'match': '4. Саша тоже поставил лайк — это мэтч! Начни с общего интереса: «Куда ходишь в походы?»',
    'signup': '2. Одна анкета для всех режимов. Проверь имя и фото в профиле. Видимость выбираешь отдельно.',
    'tour_modes': '5. Обзор · Выбери знакомства, карьеру или проекты. В каждом режиме своя информация на карточке.',
    'tour_card': 'На карточке сравни интересы или навыки. Не публикуй адрес и личные документы.',
    'tour_actions': 'Лайк выражает интерес, пропуск открывает следующую карточку. Проверяй остаток суперлайков.',
    'tour_filters': 'Фильтры сужают выдачу. Если карточек мало, попробуй убрать одно ограничение.',
    'tour_nav': 'Команда /menu открывает разделы, /guide возвращает сюда. Теперь попробуй задания 6–10.',
    'done': 'Обзор пройден. Выбери практику в Академии.',
}
GOALS = {'dating': 'Знакомства', 'projects': 'Проекты', 'career': 'Карьера', 'browse': 'Просто посмотреть'}
BACK = ('← Академия', 'back')


async def visit(db, user, kind):
    # record_visit commits. Never flush pending profile or referral changes here.
    if db is not None and user.consent_given and not (db.new or db.dirty or db.deleted):
        await core.record_visit(db, user.id, 'bot', kind)


def home(data):
    text = (f"🎓 Академия StudMatch · {len(data['completed'])}/10\n"
            f"Заработано: {data['earned']} из 50 зачётов. Баланс: {data['balance']}.\n"
            "За каждый урок — 5 зачётов один раз. "
            + ('10 дней Premium начислены.' if data['premium_granted'] else 'За все десять — 10 дней Premium.')
            + '\nТренировка без реальных действий. Выйти — /menu.')
    rows = [('Уроки 1–5 · обзор и практика', 'tour')]
    for topic, (name, *_) in PRACTICE.items():
        pos = data['positions'].get(topic, 0)
        rows.append((('', '▶ ', '✅ ')[pos] + name, 'topic:' + topic))
    return text, rows + [('💡 Подсказки по разделам', 'hints')]


def tour(data, registered):
    step = data['step']
    if step == 'done':
        return TOUR[step], [('Повторить без награды', 'review:welcome'), BACK]
    if data['skipped']:
        return 'Обзор на паузе. Прогресс сохранён.', [('Продолжить', step + ':resume'), BACK]
    if step == 'goals':
        rows = [(label, 'goals:' + goal) for goal, label in GOALS.items()]
    elif step == 'swipe':
        rows = [('❤️ Учебный лайк', 'swipe:swipe')]
    elif step == 'signup':
        if not registered:
            return 'Заполни анкету через /start и вернись в /guide. После регистрации получишь зачёты.', [BACK]
        rows = [('Проверить готовность анкеты', 'signup:signup')]
    else:
        rows = [('Начать' if step == 'welcome' else 'Дальше', step + ':next')]
    return TOUR[step], rows + [('Пропустить и сохранить', step + ':skip'), BACK]


def practice(data, topic):
    name, *questions = PRACTICE[topic]
    pos = data['positions'].get(topic, 0)
    if pos == 2:
        return name + ' · пройдено\n' + '\n'.join(q[3] for q in questions), [BACK]
    question, right, wrong, _ = questions[pos]
    answer = core.SCENARIOS[topic][pos + 1]
    code = f'{topic}:{pos}:'
    options = [(right, code + answer), (wrong, code + 'retry')]
    if (len(topic) + pos) % 2:
        options.reverse()
    prefix = questions[0][3] + '\n\n' if pos else ''
    return f'{name} · тренировка {pos + 1}/2\n{prefix}{question}', options + [BACK]


def keyboard(rows):
    builder = InlineKeyboardBuilder()
    for label, code in rows:
        builder.button(text=label, callback_data='acad:' + code)
    return builder.adjust(1).as_markup()


@router.message(Command('guide'))
async def open_guide(message, user, db):
    if message.chat.type != 'private' or not user.consent_given:
        return await message.answer('Открой /start в личном чате с ботом и прими соглашение.')
    text, rows = home(await core.guide_status(user, db))
    await message.answer(text, reply_markup=keyboard(rows))


async def transition(code, user, db):
    if code == 'back':
        return home(await core.guide_status(user, db))
    if code == 'hints':
        data = await core.guide_status(user, db)
        rows = [(('✓ ' if key in data['seen'] else '') + label, 'hint:' + key)
                for key, (label, _) in HINTS.items()]
        return '💡 Выбери раздел. Подсказки не расходуют зачёты.', rows + [BACK]
    key, _, arg = code.partition(':')
    if key == 'hint' and arg in HINTS:
        await core.guide_action(core.GuideAction(hint=arg), user, db)
        label, tip = HINTS[arg]
        return f'💡 {label}\n{tip}', [('Все подсказки', 'hints'), BACK]
    if key == 'review' and arg in TOUR:
        steps = list(TOUR)
        rows = [] if arg == 'done' else [('Дальше', 'review:' + steps[steps.index(arg) + 1])]
        return 'Повтор · ' + TOUR[arg], rows + [BACK]
    if key == 'topic' and arg in PRACTICE:
        return practice(await core.guide_status(user, db), arg)
    if key in PRACTICE:
        step, _, answer = arg.partition(':')
        if step not in ('0', '1') or answer not in ('retry', core.SCENARIOS[key][int(step) + 1]):
            raise HTTPException(409)
        body = core.GuideAction(topic=key, step=int(step), answer=answer)
        data = await core.guide_action(body, user, db)
        text, rows = practice(data, key)
        if data['awarded'] and data['premium_granted']:
            text += '\n🎉 10/10! Получено 10 дней Premium.'
    else:
        registered = bool(user.profile and user.profile.is_complete)
        data = await core.academy_status(user, db)
        if code == 'tour':
            return tour(data, registered)
        _, choices = tour(data, registered)
        if key not in TOUR or code not in dict(choices).values():
            raise HTTPException(409)
        action = core.Action(action='goals', goals=[arg], expected_step=key) if arg in GOALS else (
            core.Action(action=arg, expected_step=key))
        data = await core.academy_action(action, user, db)
        text, rows = tour(data, registered)
    if data['awarded']:
        text = f"🎓 +{data['awarded']} · Баланс: {data['balance']}\n\n{text}"
    return text, rows


@router.callback_query(F.data.startswith('acad:'))
async def navigate(callback, user, db):
    msg = callback.message
    if not isinstance(msg, Message) or msg.chat.type != 'private' or not user.consent_given:
        return await callback.answer('Открой /start в личном чате.', show_alert=True)
    code = callback.data[5:]
    if code == 'home':  # Preserve the original menu or profile photo.
        await callback.answer()
        return await open_guide(msg, user, db)
    try:
        if code.startswith('tip:') and code[4:] in HINTS:
            hint = code[4:]
            await core.guide_action(core.GuideAction(hint=hint), user, db)
            return await callback.answer(HINTS[hint][1], show_alert=True)
        text, rows = await transition(code, user, db)
    except HTTPException as error:
        await db.rollback()
        if error.status_code == 422:
            return await callback.answer('Попробуй ещё раз. Выбери другой ответ.', show_alert=True)
        if error.status_code == 403:
            return await callback.answer('Сначала заполни анкету через /start.', show_alert=True)
        if error.status_code != 409:
            raise
        return await callback.answer('Этот шаг устарел. Открой /guide для продолжения.', show_alert=True)
    await callback.answer()
    await msg.edit_text(text, reply_markup=keyboard(rows))
