"""Shared, versioned feed policy for Telegram and Mini App."""
import json
from datetime import timedelta
from sqlalchemy import select
from .models import SystemSetting

KEY = 'smart_match_v2'
LABELS = dict(tags='Общие интересы', active='Активность', fresh='Новички', school='Вуз',
              major='Направление', year='Курс', rating='Рейтинг')
SLOTS = dict(incoming='Входящие', match='Совместимость', boost='Boost', premium='Premium',
             reach='Низкий охват', random='Случайная')
ROTATION = ('incoming', 'match', 'boost', 'match', 'reach',
            'incoming', 'premium', 'match', 'reach', 'random')
DEFAULT = dict(tags=25, active=20, fresh=10, school=4, major=4, year=2, rating=5,
               day0=1, day1=3, day2=7, day3=30, **{f'slot{i}': v for i, v in enumerate(ROTATION)})


def validate(data):
    if not isinstance(data, dict):
        raise ValueError
    result = {}
    for key in DEFAULT:
        raw = str(data.get(key, ''))
        if key.startswith('slot'):
            if raw not in SLOTS:
                raise ValueError
            result[key] = raw
        else:
            if not raw.isdecimal() or len(raw) > 3 or int(raw) > (365 if key.startswith('day') else 100):
                raise ValueError
            result[key] = int(raw)
    days = [result[f'day{i}'] for i in range(4)]
    if not days[0] or days != sorted(days):
        raise ValueError
    return result


def decode(raw):
    try:
        return validate(json.loads(raw)) if raw else DEFAULT
    except (ValueError, TypeError):
        return DEFAULT


def delays(policy):
    return tuple(timedelta(days=policy[f'day{i}']) for i in range(4))


def setting():
    return select(SystemSetting.value).where(SystemSetting.key == KEY)
