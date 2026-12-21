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
    if row.get('changed'):
        from database.project_notices import flush
        target = row['owner_id'] if uid == row['candidate_id'] else row['candidate_id']
        await flush(db,target)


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


@router.callback_query(F.data.regexp(r'^pa:[0-9a-f]{12}:(?:r[0-9]{1,2}|career|portfolio|message|send|cancel)$'))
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
        if m.get('reputation'):
            lines.append(esc(m['reputation']['text'], 145))
        if team['lifecycle']=='completed' and m['id']!=uid:
            if m.get('review_status'):
                lines.append('Ваш отзыв: '+{'approved':'одобрен','pending':'на проверке','rejected':'отклонён'}[m['review_status']])
            else:
                kb.button(text='Оценить · '+m['name'][:42], callback_data=f"pr:{key}:{m['id']}")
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


@router.callback_query(F.data.regexp(r'^pstats:(7|14|30):[0-9a-f]{32}$'))
async def project_stats(callback, db, user):
    from database.founder_stats import stats
    _, period, key = callback.data.split(':')
    try:
        data = await stats(db, user.id, uuid.UUID(key), int(period))
    except PermissionError:
        return await callback.answer('Только для основателя', show_alert=True)
    await callback.answer()
    kb = InlineKeyboardBuilder()
    for days in (7, 14, 30):
        kb.button(text=f'{days} дней', callback_data=f'pstats:{days}:{key}')
    lines = [f"{esc(data['title'])} · {period} дней, МСК", 'Mini App',
             f"Выдачи: {data['deliveries']} · Просмотры: {data['views']}",
             f"Из них по продвижению: {data.get('sources', {}).get('boost', 0)}",
             f"По ссылкам: {data.get('sources', {}).get('shared', 0)} · Из подборок: {data.get('sources', {}).get('collection', 0)}",
             f"Уникальные зрители: {data['unique']}",
             f"Открытия: {data['details']} · Добавления в избранное: {data['saves']}",
             'Все каналы', f"Отклики: {data['applications']} · Приглашения: {data['invited']} · Вступления: {data['joined']}"]
    if data['unique']:
        lines.append(f"Зрители, подавшие заявку после просмотра: {100*data['converted']/data['unique']:.1f}%")
    lines.extend(f'{esc(k)}: {v}' for k,v in data['roles'].items())
    await callback.message.answer('\n'.join(lines), parse_mode='HTML', reply_markup=kb.as_markup())


@router.message(Command('scout'))
async def scout_home(message, db, user):
    from database import scouting as s
    data = await s.inbox(db, user.id)
    kb = InlineKeyboardBuilder()
    enabled = data['enabled']
    kb.button(text='Отключить поиск' if enabled else 'Включить поиск',
              callback_data='sc:off' if enabled else 'sc:on')
    await message.answer(s.CONSENT, reply_markup=kb.as_markup())
    for item in data['inbox'][:5]:
        kb = InlineKeyboardBuilder()
        for action,label in [('join','Вступить в команду'), ('decline','Отказаться'),
                             ('block','Блокировать приглашения основателя'), ('report','Спам · пожаловаться и блокировать')]:
            kb.button(text=label, callback_data=f"sc:{action}:{item['id']}")
        kb.adjust(1)
        await message.answer(f"<b>{esc(item['title'])}</b> · {esc(item['role'])}\n{esc(item['pitch'])}\nДо {item['expires']} UTC. Место не резервируется.",
                             parse_mode='HTML', reply_markup=kb.as_markup())
    if len(data['inbox']) > 5:
        await message.answer('Показаны 5 последних предложений. После ответа откройте /scout снова.')


def _scout_tag(role):
    import hashlib
    return hashlib.sha256(role.encode()).hexdigest()[:8]


@router.callback_query(F.data.startswith('sc:'))
async def scout_click(callback, db, user):
    from database import scouting as s, project_lifecycle as life
    from database.models import Project
    _, action, *args = callback.data.split(':')
    msg = callback.message
    try:
        if action in ('home','on','off'):
            if action != 'home':
                await s.toggle(db,user.id,action=='on')
            await callback.answer()
            return await scout_home(msg,db,user)
        if action in ('join','decline','block','report'):
            await s.answer(db,user.id,args[0],action)
            return await callback.answer('Вы в команде' if action=='join' else 'Предложение закрыто', show_alert=True)
        pid=uuid.UUID(args[0]);p=await db.get(Project,pid)
        if not p or p.user_id!=user.id:
            raise PermissionError
        roles=life.roles(p)
        if action=='find':
            await s.check(db,p,user.id)
            kb=InlineKeyboardBuilder()
            for role in roles:
                kb.button(text=role[:60],callback_data=f'sc:list:{pid.hex}:{_scout_tag(role)}:0')
            kb.adjust(2)
            await callback.answer()
            return await msg.answer('Выберите роль · до 10 приглашений за сутки' if roles else 'Нет открытых ролей', reply_markup=kb.as_markup())
        role=next((v for v in roles if _scout_tag(v)==args[1]),None)
        if not role:raise ValueError('Роль недоступна')
        if action in ('i','s'):
            target=await s.send(db,user.id,pid,args[2],role,'invite' if action=='i' else 'skip')
            await callback.answer('Приглашение создано' if target else 'Пропущено на 30 дней')
            if target:
                from database.project_notices import flush
                try:
                    await flush(db,target)
                except Exception:
                    logging.warning('Scout notification not confirmed')
            offset=0
        elif action=='list':
            offset=int(args[2]);await callback.answer()
        else:raise ValueError('Неизвестная команда')
        result=await s.search(db,user.id,pid,role,offset)
        if not result['people']:return await msg.answer('Нет подходящих участников')
        row=result['people'][0];kb=InlineKeyboardBuilder()
        for code,label in [('i','Пригласить'),('s','Пропустить')]:
            kb.button(text=label,callback_data=f"sc:{code}:{pid.hex}:{_scout_tag(role)}:{row['key']}")
        if len(result['people'])>1:
            kb.button(text='Далее',callback_data=f'sc:list:{pid.hex}:{_scout_tag(role)}:{offset+1}')
        kb.adjust(2,1)
        await msg.answer(f"{esc(p.title)} · {esc(role)}\nСовместимость {row['score']}%\n"+' · '.join(row['reasons']),parse_mode='HTML',reply_markup=kb.as_markup())
    except (ValueError,PermissionError,IndexError) as exc:
        await db.rollback()
        await msg.answer(esc(str(exc) or 'Предложение недоступно'),parse_mode='HTML')


@router.message(Command('projectalerts'))
async def alert_menu(message, db, user):
    from database import project_notices as n
    opts = await n.settings(db,user.id)
    kb = InlineKeyboardBuilder()
    for key,label in n.MODES.items():
        kb.button(text=('✓ ' if opts['mode']==key else '')+label,callback_data='palert:mode:'+key)
    for key,label in [('recommend','Подходящие проекты'),('weekly','Сводка основателя')]:
        kb.button(text=('✓ ' if opts[key] else '○ ')+label,callback_data=f'palert:{key}:{int(not opts[key])}')
    for start,end in [(23,9),(22,8),(0,0)]:
        kb.button(text=f'{start}:00–{end}:00' if start!=end else 'Без тишины',callback_data=f'palert:quiet:{start}:{end}')
    kb.adjust(2,2,1,1,2,1)
    quiet='нет' if opts['start']==opts['end'] else f"{opts['start']}:00–{opts['end']}:00"
    await message.answer(f"Уведомления проектов · МСК\nТихие часы: {quiet}\nПодборки в 18:00. Сводка основателя — раз в неделю. Избранное и точное время тишины настраиваются в Mini App.",reply_markup=kb.as_markup())


# Older messages used the draft prefix. Only accept known settings keys there.
@router.callback_query(F.data.regexp(r'^(?:pa|palert):(?:home|mode|quiet|recommend|weekly)(?::|$)'))
async def alert_change(callback, db, user):
    from database import project_notices as n
    _, key, *args = callback.data.split(':')
    if key == 'home' and not args:
        changes = {}
    elif key == 'mode' and len(args) == 1 and args[0] in n.MODES:
        changes = {'mode': args[0]}
    elif key == 'quiet' and len(args) == 2 and all(v.isdecimal() and int(v) < 24 for v in args):
        changes = {'start': int(args[0]), 'end': int(args[1])}
    elif key in ('recommend', 'weekly') and args in (['0'], ['1']):
        changes = {key: args[0] == '1'}
    else:
        return await callback.answer('Обновите меню: /projectalerts')
    if changes:
        await n.configure(db, user.id, **changes)
    await callback.answer()
    await alert_menu(callback.message,db,user)


@router.callback_query(F.data.startswith('pb:'))
async def boost_menu(callback, db, user):
    from database import project_boost as promo
    from database.models import Project
    import secrets
    _, raw, *args = callback.data.split(':')
    kb = InlineKeyboardBuilder()
    try:
        pid = uuid.UUID(raw)
        if len(args) == 2:
            await promo.buy(db, user.id, pid, args[0], uuid.UUID(int=int(args[1], 16)))
        data = await promo.options(db, user.id, pid)
        title = html.escape((await db.get(Project, pid)).title[:100])
        text = f'<b>Продвижение · {title}</b>\n' + data['text']
        if len(args) == 1:
            plan = args[0]
            if plan not in data['plans']:
                raise ValueError('Обновите меню')
            text += '\n\nПодтвердите: ' + data['plans'][plan]
            kb.button(text='Подтвердить', callback_data=f'pb:{pid.hex}:{plan}:{secrets.token_hex(10)}')
            kb.button(text='Отмена', callback_data=f'pb:{pid.hex}')
        else:
            for plan, label in data['plans'].items():
                kb.button(text=label, callback_data=f'pb:{pid.hex}:{plan}')
    except ValueError as exc:
        await db.rollback()
        return await callback.answer(str(exc)[:180], show_alert=True)
    kb.adjust(1)
    await callback.answer()
    await callback.message.answer(text, reply_markup=kb.as_markup() if list(kb.buttons) else None)


async def show_collection(message, db, uid, target='menu', offset=0):
    from database.project_links import LISTS, filters
    from database.crud import get_projects_feed
    from bot.handlers.browse import project_caption
    kb = InlineKeyboardBuilder()
    if target == 'menu':
        for code, (label, _) in LISTS.items():
            kb.button(text=label, callback_data=f'plist:{code}:0')
        kb.adjust(2)
        return await message.answer('Подборки · Проекты с открытым набором', reply_markup=kb.as_markup())
    listing = target in LISTS
    rows = await get_projects_feed(db, uid, limit=6, offset=offset, exclude_swiped=False,
                                   exclude_own=False, catalog_options=filters(target))
    if listing:
        text = '<b>' + LISTS[target][0] + '</b> · Открытый набор'
        if not rows:
            text += '\nСейчас нет подходящих проектов.'
        for p in rows[:5]:
            kb.button(text=p.title[:60], callback_data=f'plist:{p.id.hex}')
        if len(rows) > 5:
            kb.button(text='Ещё проекты', callback_data=f'plist:{target}:{offset+5}')
        kb.button(text='Поделиться подборкой', callback_data=f'plink:{target}')
    elif rows:
        p = rows[0]
        text = await project_caption(db, p)
        if p.user_id != uid:
            kb.button(text='Откликнуться', callback_data=f'pswipe:like:{p.id.hex}')
            kb.button(text='Пожаловаться', callback_data=f'preport:ask:{p.id.hex}')
        kb.button(text='Поделиться проектом', callback_data=f'plink:{p.id.hex}')
    else:
        text = 'Набор завершён или проект недоступен.'
    kb.button(text='Все подборки', callback_data='plist:menu')
    kb.adjust(1)
    await message.answer(text, parse_mode='HTML', reply_markup=kb.as_markup())


@router.message(Command('collections'))
async def collections_menu(message, db, user):
    if not user.consent_given:
        return await message.answer('Сначала откройте /start')
    await show_collection(message, db, user.id)


@router.callback_query(F.data.startswith('plist:'))
async def collection_page(callback, db, user):
    from database.project_links import LISTS
    _, target, *args = callback.data.split(':')
    try:
        if target != 'menu' and target not in LISTS:
            uuid.UUID(target)
        offset = int(args[0]) if args else 0
        if offset < 0 or not user.consent_given:
            raise ValueError
    except ValueError:
        return await callback.answer('Обновите меню')
    await callback.answer()
    await show_collection(callback.message, db, user.id, target, offset)


@router.callback_query(F.data.startswith('plink:'))
async def project_share(callback, db, user):
    from database import project_links as links
    from urllib.parse import urlencode
    try:
        token = await links.create(db, user.id, callback.data.split(':', 1)[1])
    except ValueError as exc:
        return await callback.answer(str(exc), show_alert=True)
    await callback.answer()
    link = links.url((await callback.bot.me()).username, token)
    kb = InlineKeyboardBuilder()
    kb.button(text='Отправить другу', url='https://t.me/share/url?' + urlencode({'url': link}))
    await callback.message.answer('Ваша реферальная ссылка · StudMatch\n' + link, reply_markup=kb.as_markup())


class PeerDraft(StatesGroup):
    score = State()
    note = State()


@router.message(Command('reputation'))
async def reputation_menu(message, db, user):
    from database.project_reputation import mine
    data = await mine(db, user.id)
    kb = InlineKeyboardBuilder()
    kb.button(text='Скрыть репутацию' if data['visible'] else 'Показывать репутацию',
              callback_data='pr:hide' if data['visible'] else 'pr:show')
    kb.button(text='Мои команды · Оставить отзыв', callback_data='tm:list')
    lines = ['<b>Репутация и достижения</b>', data['text'],
             'Учитываются завершённые проекты, в команде которых вы остались. У каждого коллеги один голос.',
             'Публикация открывает только сводку в команде и карточках ваших проектов. Тексты отзывов не публикуются.',
             f"Ваших отзывов на проверке: {data['pending']}"]
    for row in data['feedback'][:5]:
        lines.append(f"{row['score']}/5 · {esc(row['note'] or 'Без комментария', 200)}")
    await message.answer('\n'.join(lines), parse_mode='HTML', reply_markup=kb.adjust(1).as_markup())


async def send_peer_review(message, db, uid, state, note):
    from database.project_reputation import review
    data = await state.get_data()
    if len(note)>400:
        return await message.answer('До 400 символов. Сократите отзыв или нажмите «Отмена».')
    try:
        await review(db, uid, uuid.UUID(data['pid']), data['target'], data['score'], note)
    except (ValueError, KeyError) as exc:
        await db.rollback()
        await state.clear()
        return await message.answer(str(exc) if isinstance(exc, ValueError) else 'Обновите меню')
    await state.clear()
    await message.answer('Отзыв отправлен на проверку. Статус — в /teams.')


@router.callback_query(F.data.startswith('pr:'))
async def peer_action(callback, db, user, state):
    from database import teams, project_reputation as rep
    _, action, *args = callback.data.split(':')
    if action in ('home', 'show', 'hide'):
        if action != 'home':
            await rep.visibility(db, user.id, action=='show')
        await callback.answer()
        return await reputation_menu(callback.message, db, user)
    kb = InlineKeyboardBuilder()
    if action in ('score', 'send', 'cancel'):
        data = await state.get_data()
        if not args or args[0] != data.get('peer_key'):
            return await callback.answer('Обновите меню команды')
        if action == 'cancel':
            await state.clear()
            return await callback.answer('Отменено')
        if action == 'send' and 'score' in data:
            await callback.answer()
            return await send_peer_review(callback.message, db, user.id, state, '')
        if action!='score' or len(args)!=2 or args[1] not in ('1','2','3','4','5') or 'score' in data:
            return await callback.answer('Выберите участника заново')
        await state.update_data(score=int(args[1]))
        await state.set_state(PeerDraft.note)
        key = args[0]
        text = f'Оценка {args[1]}/5. Следующее текстовое сообщение станет отзывом. До 400 символов, без личных данных. После проверки текст увидит получатель.'
        kb.button(text='Отправить без текста', callback_data=f'pr:send:{key}')
    else:
        try:
            pid, target = uuid.UUID(action), int(args[0])
            team = await teams.get_team(db, user.id, pid)
            member = next((x for x in team['members'] if x['id']==target), None)
            if not member or target==user.id or team['lifecycle']!='completed' or member.get('review_status'):
                raise ValueError
        except (ValueError, IndexError):
            return await callback.answer('Отзыв недоступен')
        if await state.get_state():
            return await callback.answer('Завершите текущее действие или откройте /teams')
        key = uuid.uuid4().hex[:12]
        await state.set_state(PeerDraft.score)
        await state.set_data(dict(peer_key=key,pid=pid.hex,target=target))
        text = f"Как работалось с {member['name'][:60]} в проекте «{team['title'][:100]}»? От 1 до 5."
        for score in range(1,6):
            kb.button(text=str(score), callback_data=f'pr:score:{key}:{score}')
    kb.button(text='Отмена', callback_data=f'pr:cancel:{key}')
    await callback.answer()
    await callback.message.answer(text, parse_mode=None, reply_markup=kb.adjust(5 if action!='score' else 1,1).as_markup())


@router.message(PeerDraft.note, F.text, ~F.text.startswith('/'))
async def peer_text(message, db, user, state):
    await send_peer_review(message, db, user.id, state, message.text.strip())


def _org_key(value):
    import base64
    return base64.urlsafe_b64encode(uuid.UUID(str(value)).bytes).decode().rstrip('=')


def _org_id(value):
    import base64
    return uuid.UUID(bytes=base64.b64decode(value+'==', altchars=b'-_', validate=True))


@router.message(Command('organizations'))
async def organization_menu(message, db, user):
    from database import project_organizations as org
    data = await org.dashboard(db, user.id)
    kb = InlineKeyboardBuilder()
    for code in ('company', 'university'):
        kb.button(text='Корпоративные проекты' if code=='company' else 'Университетские проекты',callback_data=f'plist:{code}:0')
    text = 'Организации · Полномочия выдаёт администратор после проверки. Представитель подаёт собственный открытый проект. Аналитик видит только сводку.'
    await message.answer(text, reply_markup=kb.adjust(1).as_markup())
    for role in data['roles']:
        kb = InlineKeyboardBuilder()
        kb.button(text='Отчёт за 14 дней',callback_data=f"org:stats:{_org_key(role['id'])}:14")
        label = f"{org.KINDS[role['kind']]} · {role['name']} · {org.ROLES[role['role']]}"
        await message.answer(label, parse_mode=None, reply_markup=kb.as_markup())
    for page in range(0,len(data['projects']),20):
        kb = InlineKeyboardBuilder()
        for p in data['projects'][page:page+20]:
            if p['request'] and p['status']!='rejected':
                label = 'На проверке' if p['status']=='pending' else 'Подтверждён'
                kb.button(text=f"{label} · {p['title'][:24]} · {p['name'][:20]}",callback_data='org:ask:'+_org_key(p['request']))
            else:
                label = 'Отклонено · повторить' if p['status']=='rejected' else 'Привязать'
                kb.button(text=f"{label} · {p['title'][:38]}",callback_data='org:pick:'+_org_key(p['id']))
        await message.answer('Мои проекты · Выберите проект для привязки или снятия статуса. Редактирование карточки сбросит привязку.',reply_markup=kb.adjust(1).as_markup())


@router.callback_query(F.data.startswith('org:'))
async def organization_action(callback, db, user):
    from database import project_organizations as org
    _,action,*args=callback.data.split(':')
    kb=InlineKeyboardBuilder()
    try:
        if action=='home':
            await callback.answer()
            return await organization_menu(callback.message,db,user)
        key=_org_id(args[0])
        if action=='stats':
            s=await org.stats(db,user.id,key,int(args[1]))
            text=(f"{s['name']} · {s['days']} дней, МСК\nПроектов сейчас: {s['projects']} · завершено: {s['completed']}\n"
                  f"После подтверждения, за период: \nПросмотры: {s['views']} · зрители: {s['unique']}\n"
                  f"Отклики: {s['applications']} · приглашения: {s['invited']} · вступления: {s['joined']}")
            for days in (7,14,30):kb.button(text=f'{days} дней',callback_data=f'org:stats:{args[0]}:{days}')
        elif action=='pick':
            data=await org.dashboard(db,user.id)
            project=next((x for x in data['projects'] if x['id']==str(key)),None)
            if not project:raise ValueError('Проект недоступен')
            text=f"«{project['title']}» · Отправить на проверку? После одобрения название организации будет публичным, а её представителям станет доступна сводная статистика."
            for role in data['roles']:
                if role['role']=='publisher':kb.button(text='Отправить · '+role['name'][:48],callback_data=f"org:send:{args[0]}:{_org_key(role['id'])}")
        elif action=='ask':
            text='Снять привязку? Проект сохранится без отметки организации. Он перестанет учитываться в отчёте.'
            kb.button(text='Снять привязку',callback_data=f'org:remove:{args[0]}')
        elif action in ('send','remove'):
            if action=='send':await org.submit(db,user.id,key,_org_id(args[1]))
            else:await org.decide(db,key,'remove',user.id)
            await callback.answer('Отправлено на проверку' if action=='send' else 'Привязка снята')
            return await organization_menu(callback.message,db,user)
        else:raise ValueError('Обновите меню')
    except (ValueError,IndexError) as exc:
        await db.rollback()
        return await callback.answer(str(exc)[:160],show_alert=True)
    await callback.answer()
    kb.button(text='К организациям',callback_data='org:home')
    await callback.message.answer(text,parse_mode=None,reply_markup=kb.adjust(3 if action=='stats' else 1,1).as_markup())
