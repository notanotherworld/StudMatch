"""Validated project metadata. Custom labels coexist with the shared directory."""
from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, field_validator, model_validator

ROLES = {
    'Backend': ('бэкенд', 'бекенд', 'бэкенд-разработчик', 'back-end', 'backend developer'),
    'Frontend': ('фронтенд', 'front-end', 'frontend developer', 'фронтенд-разработчик'),
    'Fullstack': ('full-stack', 'фулстек'), 'Mobile': ('мобильный разработчик',),
    'ML Engineer': ('ml-инженер',), 'Data Scientist': ('дата-сайентист',),
    'DevOps': (), 'QA': ('тестировщик',), 'UI/UX Designer': ('ux/ui', 'ui/ux', 'ux designer'),
    'Design': ('дизайнер', 'дизайн', 'designer'), 'Marketing': ('маркетинг', 'маркетолог'),
    'Product Manager': ('продакт',), 'Project Manager': ('проектный менеджер',),
    'Co-founder': ('сооснователь', 'cofounder'), 'Аналитик': (), 'Исследователь': (), 'Редактор': (),
}
SKILLS = {
    'JavaScript': ('js', 'джаваскрипт'), 'TypeScript': ('ts',), 'Python': ('питон', 'пайтон'),
    'React': ('react.js', 'reactjs'), 'Node.js': ('nodejs',), 'Vue': ('vue.js',),
    'PostgreSQL': ('postgres', 'постгрес'), 'FastAPI': ('fast api',), 'Figma': ('фигма',),
    'Docker': ('докер',), 'C++': (), 'C#': (), 'Java': (), 'Kotlin': (), 'Swift': (), 'Go': ('golang',),
    'SQL': (), 'Unity': (), 'Git': (), 'HTML': (), 'CSS': (), 'Blender': (), 'Дизайн': (), 'SMM': (),
}
CATEGORIES = ['IT', 'Искусственный интеллект', 'Наука', 'Бизнес', 'Дизайн', 'Медиа',
              'Образование', 'Социальные проекты', 'Игры', 'Медицина', 'Экология', 'Спорт', 'Другое']
DIRECTORY = dict(roles=list(ROLES), skills=list(SKILLS), categories=CATEGORIES)
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Count = Annotated[StrictInt, Field(ge=1, le=10000)]
Hours = Annotated[StrictInt, Field(ge=1, le=168)]


def canonical(value, directory):
    value = value.strip()
    for key, aliases in directory.items():
        if value.casefold() == key.casefold() or value.casefold() in aliases:
            return key
    return value


def unique(items, directory=None):
    out = {}
    for item in items:
        name = canonical(item, directory or {})
        out.setdefault(name.casefold(), name)
    return list(out.values())


class ProjectFields(BaseModel):
    model_config = ConfigDict(extra='forbid')
    experience: Label | None = None
    format: Label | None = None
    hours: Hours | None = None

    def stored(self):
        return self.model_dump(mode='json', exclude_none=True)


class ProjectDetails(ProjectFields):
    category: Label | None = None
    skills: list[Label] | None = Field(None, max_length=60)
    openings: dict[Label, Count] | None = Field(None, max_length=40)
    city: Label | None = None
    university: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] | None = None
    start_date: date | None = None
    end_date: date | None = None
    deadline: date | None = None
    team_size: Count | None = None
    recruitment: Literal['open', 'paused', 'closed'] | None = None

    @field_validator('deadline', 'start_date', 'end_date', mode='before')
    @classmethod
    def validate_date(cls, v):
        if v is not None and (not isinstance(v, str) or date.fromisoformat(v).isoformat() != v):
            raise ValueError('Укажите дату в формате ГГГГ-ММ-ДД')
        return v

    @model_validator(mode='after')
    def normalized(self):
        if self.end_date and any(d and d > self.end_date for d in (self.start_date, self.deadline)):
            raise ValueError('Проверьте даты проекта и окончания набора')
        if self.skills:
            self.skills = unique(self.skills, SKILLS)
        if self.openings:
            slots = {canonical(k, ROLES): count for k, count in self.openings.items()}
            if len(unique(slots)) != len(self.openings):
                raise ValueError('Повторяющиеся роли в списке мест')
            self.openings = slots
        return self


class ProjectPreferences(ProjectFields):
    roles: list[Label] | None = Field(None, max_length=40)
    categories: list[Label] | None = Field(None, max_length=40)
    conditions: list[Label] | None = Field(None, max_length=20)
    portfolio: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]] | None = Field(None, max_length=12)

    @model_validator(mode='after')
    def normalized(self):
        for link in self.portfolio or []:
            url = urlsplit(link)
            if (url.scheme != 'https' or not url.hostname or url.username is not None or url.port == 0
                    or any(ch.isspace() or ord(ch) < 32 or ch == chr(92) for ch in link)):
                raise ValueError('Укажите HTTPS-ссылку на портфолио без логина и пароля')
        if self.roles:
            self.roles = unique(self.roles, ROLES)
        if self.categories:
            self.categories = unique(self.categories)
        if self.conditions:
            self.conditions = unique(self.conditions)
        return self
