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
