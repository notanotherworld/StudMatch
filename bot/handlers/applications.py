"""Native Telegram project applications; the same state machine as Mini App."""
import html
import logging
import uuid
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

router = Router(name='applications')
router.message.filter(F.chat.type == 'private')
router.callback_query.filter(F.message.chat.type == 'private')
LABEL = dict(pending='Отправлено', viewed='Просмотрено', shortlisted='На рассмотрении',
             accepted='Взаимный интерес', rejected='Отклонено', invited='Приглашение в команду',
             joined='В команде', withdrawn='Заявка отозвана', expired='Набор завершён')
ACTIONS = dict(shortlisted='На рассмотрение', accepted='Принять отклик', rejected='Отклонить',
               invited='Пригласить в команду', joined='Вступить в команду', withdrawn='Отозвать заявку')


class Draft(StatesGroup):
    editing = State()
    message = State()


def esc(value, limit=400):
    return html.escape(str(value or '')[:limit])


async def card(db, row, founder):
    parts = [f"<b>{esc(row['title'], 200)}</b>", esc(row['role'], 100), LABEL[row['status']]]
    if founder:
        from database.crud import get_user
        u = await get_user(db, row['candidate_id'])
        p = u.profile if u else None
        if p:
            parts.append(esc(p.name, 80))
        if p and row['status'] not in ('withdrawn', 'expired', 'rejected'):
            parts.extend(esc(getattr(p, k, ''), 180) for k in ('project_role','project_skills','project_bio'))
            if row['share_career']:
                parts.extend(esc(getattr(p, k, ''), 180) for k in ('career_goal','career_custom_skills','career_work_format'))
            if row['share_portfolio']:
                links = (getattr(p, 'project_preferences', None) or {}).get('portfolio') or [p.career_portfolio_url]
                parts.append(esc('\n'.join(filter(None, links)), 650))
    parts.append(esc(row['message'], 1000))
    return '\n'.join(filter(None, parts))


async def notify(db, row, uid):
    from bot.utils.multi_bot import send_message_to_user
    if not row.get('changed'):
        return
    target = row['owner_id'] if uid == row['candidate_id'] else row['candidate_id']
    label = 'Новый отклик' if row['status'] == 'pending' else LABEL[row['status']]
    try:
        await send_message_to_user(target, f"{label}: <b>{esc(row['title'])}</b> · {esc(row['role'])}\n/applications", db=db)
    except Exception as exc:
        logging.warning('Project notification: %s', type(exc).__name__)


async def editor(msg, data):
    kb = InlineKeyboardBuilder()
    key = data['draft']
    for i, role in enumerate(data['roles']):
        kb.button(text=('✓ ' if data['role'] == role else '') + role[:50], callback_data=f'pa:{key}:r{i}')
    for k, label in [('career', 'Карьерная анкета'), ('portfolio', 'Портфолио')]:
        kb.button(text=('☑ ' if data[k] else '☐ ') + label, callback_data=f'pa:{key}:{k}')
    for k, label in [('message', 'Добавить сообщение'), ('send', 'Отправить'), ('cancel', 'Отмена')]:
        kb.button(text=label, callback_data=f'pa:{key}:{k}')
    kb.adjust(1)
    price = ' · 1 суперлайк' if data['star'] else ''
    await msg.answer(f"<b>{esc(data['title'])}</b>{price}\nВыберите роль и данные для передачи автору.\n{esc(data.get('note'), 1000)}", reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith('preport:'))
async def report_project(callback, db, user):
    from database.crud import get_project
    from database.project_lifecycle import act
    try:
        _, step, key = callback.data.split(':')
        pid = uuid.UUID(key)
        project = await get_project(db, pid)
        if not project or project.user_id == user.id:
            return await callback.answer('Жалоба недоступна', show_alert=True)
        if step == 'ask':
            buttons = InlineKeyboardBuilder()
            for reason in ('Спам', 'Обман', 'Другое'):
                buttons.button(text=reason, callback_data=f'preport:{reason}:{pid.hex}')
            buttons.adjust(1)
            await callback.answer()
            return await callback.message.answer('Выберите причину жалобы на проект «' + esc(project.title, 80) + '»',
                                                 reply_markup=buttons.as_markup())
        if step not in ('Спам', 'Обман', 'Другое'):
            raise ValueError
        await act(db, user.id, pid, 'report', reason=step)
    except ValueError:
        return await callback.answer('Жалоба недоступна', show_alert=True)
    await callback.answer('Жалоба отправлена модераторам', show_alert=True)
    await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.regexp(r'^pswipe:(like|superlike):'))
async def begin(callback, state, db, user):
    from database.crud import get_project
    from database.project_availability import is_recruiting
    from database import applications as apps
    _, action, key = callback.data.split(':')
    p = await get_project(db, uuid.UUID(key))
    if not is_recruiting(p) or p.user_id == user.id:
        return await callback.answer('Набор недоступен', show_alert=True)
    if await apps.find_application(db, user.id, p.id):
        return await callback.answer('Заявка уже есть. См. /applications', show_alert=True)
    from database.project_lifecycle import roles as available_roles
    roles = list(available_roles(p)) or ['Участник']
    data = dict(draft=uuid.uuid4().hex[:12], pid=str(p.id), title=p.title, roles=roles[:40], role=roles[0],
                star=action == 'superlike', career=False, portfolio=False, note='')
    await state.set_state(Draft.editing)
    await state.set_data(data)
    await callback.answer()
    await editor(callback.message, data)


@router.message(Draft.message, F.text, ~F.text.startswith('/'))
async def note(message, state):
    if len(message.text) > 1000:
        return await message.answer('Максимум 1000 символов.')
    data = await state.update_data(note=message.text.strip())
    await state.set_state(Draft.editing)
    await editor(message, data)


@router.callback_query(F.data.startswith('pa:'))
async def change(callback, state, db, user):
    from database import applications as apps
    _, key, action = callback.data.split(':')
    data = await state.get_data()
    if key != data.get('draft'):
        return await callback.answer('Откройте свежую форму', show_alert=True)
    if action == 'cancel':
        await state.clear()
        return await callback.answer('Отменено')
    if action == 'message':
        await state.set_state(Draft.message)
        await callback.answer()
        return await callback.message.answer('Напишите сообщение для основателя, до 1000 символов.')
    if action == 'send':
        try:
            row = await apps.submit(db, user.id, uuid.UUID(data['pid']), role=data['role'], message=data['note'],
                superlike=data['star'], share_career=data['career'], share_portfolio=data['portfolio'])
        except apps.ApplicationError as exc:
            return await callback.answer(str(exc)[:180], show_alert=True)
        await state.clear()
        await callback.answer('Отклик отправлен' if row['changed'] else 'Заявка уже есть')
        await callback.message.answer('Статус заявки: /applications')
        if row['changed']:
            from database.crud import track_daily_quest_event
            await track_daily_quest_event(db, user.id, 'swipes_15')
            await track_daily_quest_event(db, user.id, 'likes_5')
        from bot.handlers.browse import send_next_card
        await send_next_card(callback.bot, callback.message.chat.id, user, db)
        return await notify(db, row, user.id)
    if action in ('career', 'portfolio'):
        data[action] = not data[action]
    elif action.startswith('r') and action[1:].isdigit() and int(action[1:]) < len(data['roles']):
        data['role'] = data['roles'][int(action[1:])]
    await state.set_state(Draft.editing)
    await state.set_data(data)
    await callback.answer()
    await editor(callback.message, data)


async def inbox(msg, db, uid, pid=None, index=0, role_idx=0):
    from database import applications as apps
    from database.crud import get_user_projects
    kb = InlineKeyboardBuilder()
    if pid:
        rows = await apps.list_for_project(db, uid, pid)
        roles = sorted({row['role'] for row in rows})
        if 0 < role_idx <= len(roles):
            rows = [row for row in rows if row['role'] == roles[role_idx-1]]
        if roles:
            label = roles[role_idx-1] if 0 < role_idx <= len(roles) else 'Все роли'
            kb.button(text=f'Роль: {label[:40]} →', callback_data=f'pi:{pid.hex}:0:{(role_idx+1)%(len(roles)+1)}')
        kb.button(text='Мои отклики', callback_data='pi:mine:0:0')
    else:
        rows = await apps.list_mine(db, uid)
        for p in (await get_user_projects(db, uid))[:40]:
            kb.button(text='Отклики: ' + p.title[:42], callback_data=f'pi:{p.id.hex}:0:0')
    text = 'Пока нет откликов.'
    if rows:
        index = min(index, len(rows)-1)
        row = rows[index]
        if pid and row['status'] == 'pending':
            row = await apps.transition(db, uid, uuid.UUID(row['id']), 'viewed')
            await notify(db, row, uid)
        text = f'{index + 1} из {len(rows)}\n' + await card(db, row, bool(pid))
        statuses = []
        if pid:
            if row['status'] in ('pending','viewed'):
                statuses.append('shortlisted')
            if row['status'] in ('pending','viewed','shortlisted'):
                statuses.extend(['accepted','rejected','invited'])
            if row['status'] == 'accepted':
                statuses.append('invited')
        elif row['status'] not in ('joined','expired','withdrawn','rejected'):
            if row['status'] == 'invited':
                statuses.append('joined')
            statuses.append('withdrawn')
        for status in statuses:
            kb.button(text=ACTIONS[status],callback_data=f"pd:{row['id']}:{status}")
        for step, label in [(-1,'← Назад'), (1,'Далее →')]:
            if 0 <= index+step < len(rows):
                kb.button(text=label, callback_data=f"pi:{pid.hex if pid else 'mine'}:{index+step}:{role_idx}")
    kb.adjust(1)
    await msg.answer(text, reply_markup=kb.as_markup() if list(kb.buttons) else None, disable_web_page_preview=True)


@router.message(Command('applications'))
async def mine(message, db, user):
    await inbox(message, db, user.id)


@router.callback_query(F.data.regexp(r'^(pi:|pd:|fcand:)'))
async def manage(callback, db, user):
    from database import applications as apps
    bits = callback.data.split(':')
    try:
        if bits[0] == 'pi' or bits[:2] == ['fcand','list']:
            key, idx, role = bits[1:] if bits[0] == 'pi' else (bits[2], '0', '0')
            await callback.answer()
            return await inbox(callback.message, db, user.id, None if key == 'mine' else uuid.UUID(key), int(idx), int(role))
        if bits[0] == 'pd':
            aid, status = bits[1:]
        else:
            row = await apps.find_application(db, int(bits[3]), uuid.UUID(bits[2]))
            if not row or row['owner_id'] != user.id:
                raise apps.ApplicationError('Заявка недоступна')
            aid, status = row['id'], {'accept':'accepted', 'skip':'rejected'}[bits[1]]
        row = await apps.transition(db, user.id, uuid.UUID(aid), status)
        await callback.answer(LABEL[row['status']])
        await callback.message.answer(f"{esc(row['title'])}: {LABEL[row['status']]} · /applications")
        await notify(db, row, user.id)
    except (ValueError, KeyError, IndexError, apps.ApplicationError):
        await callback.message.answer('Заявка недоступна или её статус изменился. Обновите /applications')


TEAM_EVENTS = dict(joined='Вступление', leave='Выход', remove='Исключение', promote='Назначение сооснователем',
                   demote='Снятие статуса сооснователя', role='Смена роли', openings='Изменение набора',
                   chat='Изменение чата', complete='Завершение проекта', portfolio='Портфолио')


async def team_list(message, db, uid):
    from database import teams
    rows = await teams.list_teams(db, uid)
    if not rows:
        return await message.answer('У тебя пока нет команд.')
    for start in range(0, len(rows), 40):
        kb = InlineKeyboardBuilder()
        for row in rows[start:start + 40]:
            badge = 'Владелец' if uid == row['owner_id'] else 'Участник'
            kb.button(text=f"{badge} · {row['title'][:45]}", callback_data=f"tm:view:{uuid.UUID(row['project_id']).hex}")
        await message.answer('Мои команды', reply_markup=kb.adjust(1).as_markup())


@router.message(Command('teams'))
async def my_teams(message, db, user, state):
    await state.clear()
    await team_list(message, db, user.id)


async def team_panel(message, team, uid, page=0):
    key = uuid.UUID(team['project_id']).hex
    kb = InlineKeyboardBuilder()
    members = team['members']
    owner = uid == team['owner_id']
    active = team['lifecycle'] not in ('completed', 'blocked', 'archived')
    lines = [f"<b>{esc(team['title'])}</b> · {esc(team['lifecycle'])}", '<b>Участники</b>']
    for m in members[page:page + 10]:
        badge = ' · владелец' if m['id'] == team['owner_id'] else ' · сооснователь' if m['cofounder'] else ''
        lines.append(f"{esc(m['name'], 60)} — {esc(m['role'], 60)}{badge}")
        if active and owner and m['id'] != uid:
            kb.button(text=f"Настроить · {str(m['name'])[:45]}", callback_data=f"tm:member:{key}:{m['id']}")
    if page:
        kb.button(text='← Назад', callback_data=f'tm:view:{key}:{page - 10}')
    if page + 10 < len(members):
        kb.button(text='Ещё участники →', callback_data=f'tm:view:{key}:{page + 10}')
    lines.append('<b>Свободно / всего</b>')
    for role, total in team['openings'].items():
        lines.append(f"{esc(role, 80)}: {team['remaining'].get(role, 0)}/{total}")
    if team['chat']:
        lines.append('Чат: ' + esc(team['chat']))
    lines.append('<b>История</b>')
    for e in team['history']:
        label = TEAM_EVENTS.get(e['action'], e['action'])
        lines.append(f"{esc(e['at'], 10)} · {esc(label, 60)} · {esc(e['name'], 60)} {esc(e['role'], 60)}")
    if active and owner:
        kb.button(text='Изменить чат', callback_data=f'tm:chat:{key}')
        kb.button(text='Места по ролям', callback_data=f'tm:openings:{key}')
        kb.button(text='Завершить проект', callback_data=f'tm:end:{key}')
    elif active:
        kb.button(text='Выйти из команды', callback_data=f'tm:exit:{key}')
    if team['lifecycle'] == 'completed':
        label = 'Убрать из портфолио' if team['portfolio'] else 'Добавить в портфолио'
        kb.button(text=label, callback_data=f"tm:portfolio:{key}:{int(not team['portfolio'])}")
    kb.button(text='Мои команды', callback_data='tm:list')
    text = ''
    for line in lines:
        if len(text) + len(line) > 4000:
            await message.answer(text, parse_mode='HTML', disable_web_page_preview=True)
            text = ''
        text += line + '\n'
    await message.answer(text, parse_mode='HTML', reply_markup=kb.adjust(1).as_markup(), disable_web_page_preview=True)


class TeamEdit(StatesGroup):
    value = State()


def parse_openings(text):
    result = {}
    for line in text.splitlines():
        role, _, count = line.rpartition(':')
        role, count = role.strip(), count.strip()
        if not role or role in result or not count.isdecimal():
            raise ValueError('Укажи каждую роль один раз, например QA: 2')
        result[role] = int(count)
    if not result:
        raise ValueError('Укажи роли и количество мест.')
    return result


@router.message(TeamEdit.value, F.text, ~F.text.startswith('/'))
async def team_value(message, db, user, state):
    from database import teams
    data = await state.get_data()
    pid, action = uuid.UUID(data['team_key']), data['team_action']
    text = message.text.strip()
    try:
        if action == 'role':
            kwargs = dict(target=data['member'], role=text)
        elif action == 'chat':
            kwargs = dict(chat='' if text == '-' else text)
        else:
            kwargs = dict(openings=parse_openings(text))
        await teams.change(db, user.id, pid, action, **kwargs)
    except ValueError as exc:
        return await message.answer(f'{esc(exc)}\nПовтори ввод или отмени через /teams.', parse_mode='HTML')
    await state.clear()
    await message.answer('Сохранено · /teams')
    await team_panel(message, await teams.get_team(db, user.id, pid), user.id)


@router.callback_query(F.data.startswith('tm:'))
async def team_action(callback, db, user, state):
    from database import teams
    await state.clear()
    if callback.data == 'tm:list':
        await callback.answer()
        return await team_list(callback.message, db, user.id)
    try:
        _, action, key, *args = callback.data.split(':')
        pid = uuid.UUID(key)
        num = int(args[0]) if args else 0
        team = await teams.get_team(db, user.id, pid)
        if action == 'view':
            await callback.answer()
            return await team_panel(callback.message, team, user.id, num)
        if action not in ('portfolio', 'exit', 'leave') and user.id != team['owner_id']:
            raise ValueError('Только для владельца проекта')
        kb = InlineKeyboardBuilder()
        member = next((m for m in team['members'] if m['id'] == num and num != team['owner_id']), None)
        if action in ('member', 'kick', 'remove', 'promote', 'demote', 'role') and not member:
            raise ValueError('Участник недоступен')
        if action == 'member':
            prompt = f"{esc(member['name'])} · {esc(member['role'])}"
            option, label = ('demote', 'Снять звание сооснователя') if member['cofounder'] else ('promote', 'Назначить сооснователем')
            for op, title in [('role', 'Роль'), (option, label), ('kick', 'Исключить')]:
                kb.button(text=title, callback_data=f'tm:{op}:{key}:{num}')
        elif action in ('kick', 'exit', 'end'):
            op = {'kick': 'remove', 'exit': 'leave', 'end': 'complete'}[action]
            prompt = f"{esc(team['title'])} · " + (f"Исключить {esc(member['name'])}?" if action == 'kick'
                      else 'Выйти из команды?' if action == 'exit' else 'Завершить проект?')
            kb.button(text='Подтвердить', callback_data=f'tm:{op}:{key}:{num}')
        elif action in ('role', 'chat', 'openings'):
            prompt = {'role': 'Пришли новую роль.', 'chat': 'Пришли ссылку https://t.me/… или «-», чтобы удалить чат.',
                      'openings': 'Пришли полный список ролей, включая занятые места. Каждая с новой строки:\nQA: 2\nDev: 1'}[action]
            await state.set_data(dict(team_key=key, team_action=action, member=num))
            await state.set_state(TeamEdit.value)
        else:
            if action in ('remove', 'promote', 'demote'):
                kwargs = dict(target=num)
            elif action == 'portfolio' and args in (['0'], ['1']):
                kwargs = dict(enabled=bool(num))
            elif action in ('complete', 'leave'):
                kwargs = {}
            else:
                raise ValueError('Неизвестное действие')
            await teams.change(db, user.id, pid, action, **kwargs)
            if action == 'leave':
                await callback.answer('Ты вышел из команды')
                return await team_list(callback.message, db, user.id)
            team = await teams.get_team(db, user.id, pid)
            await callback.answer('Сохранено')
            return await team_panel(callback.message, team, user.id)
        kb.button(text='Назад', callback_data=f'tm:view:{key}')
        await callback.answer()
        await callback.message.answer(prompt, parse_mode='HTML', reply_markup=kb.adjust(1).as_markup())
    except ValueError as exc:
        await callback.answer(str(exc)[:180] or 'Команда недоступна', show_alert=True)
