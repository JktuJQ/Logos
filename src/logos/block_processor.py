class EntityType(str, Enum):
    THEOREM = "theorem"
    DEFINITION = "definition"
    AXIOM = "axiom"
    EXERCISE = "exercise"
    OTHER = "other"          # примеры, замечания — тоже трекаем


@dataclass
class Entity:
    type: EntityType
    number: str | None
    text: str
    start_block_idx: int
    last_block_idx: int


# ---- regex-слой ----

EXERCISE_VERB = re.compile(
    r"^\s*(?:\d+\.\s*)?"
    r"(?:Написать|Доказать|Найти|Вычислить|Показать|Определить|Построить|"
    r"Решить|Проверить|При\s+каком|Под\s+каким|В\s+каких|Какова|Что\s+можно|"
    r"Дать|Исследовать|Выяснить)",
    re.IGNORECASE,
)
EXERCISE_NUM = re.compile(r"^\s*(\d{3,5}(?:\.\d+)?)\.\s+\S")
SUBHEADER    = re.compile(r"^\s*(\d{1,2})\.\s+([А-ЯЁ][^\n]{2,80})$")

STRONG_PATTERNS = [
    (EntityType.THEOREM, re.compile(
        r"^\s*(?:Теорема|Лемма|Следствие|Утверждение|Предложение)\b", re.IGNORECASE)),
    (EntityType.DEFINITION, re.compile(r"^\s*Определение\b", re.IGNORECASE)),
    (EntityType.AXIOM, re.compile(r"^\s*Аксиома\b", re.IGNORECASE)),
    (EntityType.OTHER, re.compile(r"^\s*(?:Пример|Замечание)\b", re.IGNORECASE)),
]
NUMBER_AFTER_MARKER = re.compile(
    r"^\s*(?:Теорема|Лемма|Следствие|Утверждение|Предложение|"
    r"Определение|Аксиома|Пример|Задача)\s+([\dIVXLCDM]+(?:\.[\d]+)?)",
    re.IGNORECASE,
)


def is_formula_block(block: Block) -> bool:
    t = block.text.strip()
    return t.startswith("$$") or (t.count("$") >= 2 and len(t) < 300)


def is_subheader(block: Block) -> bool:
    t = block.text.strip()
    if len(t) > 100:
        return False
    if EXERCISE_VERB.match(t) or EXERCISE_NUM.match(t):
        return False
    return bool(SUBHEADER.match(t))


def strong_classify(block: Block) -> tuple[EntityType, str | None] | None:
    t = block.text.strip()
    if EXERCISE_NUM.match(t):
        return EntityType.EXERCISE, EXERCISE_NUM.match(t).group(1)
    if EXERCISE_VERB.match(t) and not is_subheader(block):
        return EntityType.EXERCISE, None
    for etype, pat in STRONG_PATTERNS:
        if pat.match(t):
            nm = NUMBER_AFTER_MARKER.match(t)
            return etype, (nm.group(1) if nm else None)
    return None


# ---- LLM-схемы ----

class ContinuationChoice(str, Enum):
    theorem = "theorem"
    definition = "definition"
    axiom = "axiom"
    exercise = "exercise"
    other = "other"
    new_entity = "new_entity"
    noise = "noise"


class ContinuationDecision(BaseModel):
    choice: ContinuationChoice


class EntityClassification(BaseModel):
    kind: Literal["axiom", "theorem", "definition", "exercise", "other"]


SYSTEM_CONT = """Ты помогаешь размечать русский математический текст.
Дан новый фрагмент и список «живых» сущностей. Реши, продолжением какой сущности он является,
или new_entity (новая сущность с явным маркером), или noise (служебный текст/шум).

Продолжение: доказательство, пояснение, формула, вторая часть формулировки,
пункт перечисления (а), б), в)), уточнение.
Новая сущность: новый факт с явным маркером.
"""

SYSTEM_CLS = """Классифицируй фрагмент русского математического текста.
axiom — аксиома
theorem — теорема, лемма, следствие, утверждение
definition — определение, «назовём», «будем называть»
exercise — задача, упражнение, «Доказать, что»
other — всё остальное
"""


class BlockProcessor:
    def __init__(self, llm, model: str, patience: int = 5):
        self.llm = llm
        self.model = model
        self.patience = patience
        self.entities: list[Entity] = []
        self.last_by_type: dict[EntityType, Entity] = {}

    def process(self, blocks: list[Block]) -> list[Entity]:
        for idx, block in enumerate(blocks):
            try:
                self._process_one(block, idx)
            except Exception as e:
                print(f"[idx={idx}] {type(e).__name__}: {e}")
        return self.entities

    # --- шаги ---

    def _process_one(self, block: Block, idx: int) -> None:
        if block.type == "discarded":
            return
        text = block.text.strip()
        if not text:
            return

        if is_formula_block(block):
            self._attach_to_most_recent(text, idx)
            return

        if is_subheader(block):
            return

        strong = strong_classify(block)
        if strong is not None:
            etype, num = strong
            self._start_new(etype, num, text, idx)
            return

        live = {
            e: ent for e, ent in self.last_by_type.items()
            if idx - ent.last_block_idx <= self.patience
        }
        if not live:
            return

        if len(live) == 1:
            (_, ent), = live.items()
            self._attach(ent, text, idx)
            return

        decision = self._ask_continuation(text, live)
        if decision.choice.value in {e.value for e in live}:
            self._attach(live[EntityType(decision.choice.value)], text, idx)
        elif decision.choice == ContinuationChoice.new_entity:
            etype = self._ask_classification(text)
            if etype is not None:
                self._start_new(etype, None, text, idx)
        # noise → drop

    # --- helpers ---

    def _attach_to_most_recent(self, text: str, idx: int) -> None:
        alive = [e for e in self.entities
                 if idx - e.last_block_idx <= self.patience]
        if not alive:
            return
        self._attach(max(alive, key=lambda e: e.last_block_idx), text, idx)

    def _attach(self, entity: Entity, text: str, idx: int) -> None:
        entity.text = entity.text + "\n" + text
        entity.last_block_idx = idx
        self.last_by_type[entity.type] = entity

    def _start_new(self, etype: EntityType, number: str | None,
                   text: str, idx: int) -> None:
        e = Entity(etype, number, text, start_block_idx=idx, last_block_idx=idx)
        self.entities.append(e)
        self.last_by_type[etype] = e

    def _ask_continuation(
        self, text: str, live: dict[EntityType, Entity]
    ) -> ContinuationDecision:
        lines = ["Кандидаты (последние 300 символов):"]
        for etype, e in live.items():
            tail = e.text[-300:].replace("\n", " ")
            lines.append(f"- [{etype.value}] …{tail}")
        user = "Фрагмент:\n<<<\n" + text[:500] + "\n>>>\n\n" + "\n".join(lines)
        resp = self.llm.chat(
            model=self.model,
            messages=[{"role": "system", "content": SYSTEM_CONT},
                      {"role": "user", "content": user}],
            format=ContinuationDecision.model_json_schema(),
            options={"temperature": 0, "num_predict": 30},
        )
        return ContinuationDecision.model_validate_json(resp.message.content)

    def _ask_classification(self, text: str) -> EntityType | None:
        resp = self.llm.chat(
            model=self.model,
            messages=[{"role": "system", "content": SYSTEM_CLS},
                      {"role": "user", "content": text[:500]}],
            format=EntityClassification.model_json_schema(),
            options={"temperature": 0, "num_predict": 20},
        )
        cls = EntityClassification.model_validate_json(resp.message.content)
        try:
            return EntityType(cls.kind)
        except ValueError:
            return None