# catalog

Библиотечный каталог на Python 3.13 с чистой архитектурой, JSON-хранилищем версии 2 с автоматической миграцией v1 → v2, синхронизированным индексом по категориям, read-only обёрткой, откатом операций (`undo`) и CLI-раннером.

Вместо пересказа базовых требований здесь собраны инженерные решения, архитектурные компромиссы и неочевидные детали, благодаря которым эта реализация получилась надёжной и расширяемой.

---

## Ключевые архитектурные решения

### 1. Изолированная доменная модель `Book` и нормализация на границе создания
Сущность `Book` реализована как замороженный датакласс (`@dataclass(frozen=True)`), который не зависит от формата хранения, репозитория или CLI:
* **Строгая валидация в `__post_init__`:** проверяются типы и границы значений (`year` — строго `int` и не больше текущего года, `edition` — положительный `int` ≥ 1, строковые поля — непустые строки после `.strip()`). Проверка `type(x) is not int` сознательно отсекает `bool`, который в Python является подклассом `int`.
* **Нормализация полей:** строки очищаются от краевых пробелов ещё при конструировании объекта, но при этом сохраняется иммутабельность (`object.__setattr__` внутри `__post_init__`), так что после создания книгу нельзя случайно мутировать извне.
* **Точный контекст ошибок:** при нарушении инварианта выбрасывается `InvalidEntityError(message, field=...)` с указанием конкретного проблемного поля.

### 2. Синхронизированный индекс по категории и сохранение порядка итерации
В `BookCatalog` данные хранятся в словаре `_items: dict[str, Book]` с параллельным индексом `_category_index: dict[str, set[str]]`:
* **Быстрый поиск без рассинхрона:** `add` и `remove` обновляют и основное хранилище, и индекс категорий. Если в категории больше не остаётся книг, ключ удаляется из `_category_index`, чтобы индекс не копил пустые множества.
* **Предсказуемый порядок и защита внутренних коллекций:** `find_by_category` собирает результат в порядке обхода `_items`, а `find_by_name` ищет подстроку без учёта регистра. Оба метода возвращают **новый список**, поэтому мутации результата снаружи (например, `.clear()` или `.append()`) не ломают состояние каталога.

### 3. Разделение ролей: `ReadOnlyCatalogView` и `UndoableBookCatalog`
Вместо того чтобы навешивать всё поведение на один монолитный класс, дополнительные режимы вынесены в отдельные классы:
* **`ReadOnlyCatalogView`:** даёт доступ к чтению (`get`, `find_by_category`, `find_by_name`, `len`, итерация, `in`), но блокирует запись через переопределение `__setattr__` и `__delattr__`. При этом в `__init__` используется `object.__setattr__`, а поле `_catalog: BookCatalog` явно объявлено на классе — так защита работает в рантайме и не вызывает ложных ошибок у Pylance/Pyright.
* **`UndoableBookCatalog`:** наследует `BookCatalog` и ведёт стек успешных мутаций (`_UndoAction`). Неудачные операции (например, `add` с дубликатом `item_id` или `remove` несуществующего ID) выбрасывают исключение **до** записи в стек — поэтому `undo()` никогда не откатывает то, что не произошло.

### 4. JSON v2, миграция v1 → v2 и атомарность при ошибках чтения
Модуль `storage.py` работает с форматом версии 2, но умеет прозрачно мигрировать данные версии 1:
* **Миграция v1 → v2:** при загрузке файла с `"format_version": 1` и старым набором полей книги добавляется `"edition": 1` и версия нормализуется до `2`, после чего каждая запись проходит стандартную валидацию через `Book(**data)`.
* **Строгость к структуре и версиям:** неподдерживаемые версии (например, `99`) поднимают `UnsupportedVersionError`, а битый JSON, неверный тип корня или лишние/недостающие ключи — `CorruptedFileError` с привязкой к пути файла.
* **Безопасность при сбоях:** ошибки валидации и чтения поднимаются до того, как вызывающий код успеет перезаписать живой каталог.

### 5. Единая граница ошибок в CLI (`src/catalog/__main__.py`)
Консольный интерфейс отделён от доменной логики и переводит синтаксические ошибки `argparse` в общий поток ошибок:
* **`CatalogArgumentParser`:** переопределяет `.error()`, выбрасывая `CatalogError` вместо прямого выхода из `argparse`, чтобы все ошибки CLI обрабатывались единообразно.
* **Согласованные коды возврата:** `CatalogError`, `CorruptedFileError` и `OSError` перехватываются на верхнем уровне `main()`, печатаются в `sys.stderr` и возвращают код выхода `2` (успешный сценарий завершается кодом `0`).

---

## Запуск и проверка

### Запуск тестов (`pytest`)
Из корня проекта в PowerShell:

```powershell
$env:PYTHONPATH = "src"
pytest -v
```

*(Либо без установки переменной окружения: `python -m pytest -v` при добавленных `pythonpath = ["src"]` и `testpaths = ["tests"]` в `pyproject.toml`.)*

### Запуск CLI-сценариев
```powershell
$env:PYTHONPATH = "src"
python -m catalog --file demo.json seed --force
python -m catalog --file demo.json list
python -m catalog --file demo.json find --name clean
python -m catalog --file demo.json find --category Craft --name ref
python -m catalog --file demo.json undo-demo
```

---

## Архитектура системы

### Зависимости модулей
```mermaid
flowchart TB
    subgraph CLI["CLI"]
        direction LR
        MAIN["<b>__main__.py</b><br/><i>seed · list · find · undo-demo</i><br/>обработка ошибок"]
    end

    subgraph APP["Application"]
        direction LR
        REPO["<b>repository.py</b><br/><i>BookCatalog (внутри — <code>_category_index</code>)</i><br/><i>ReadOnlyCatalogView · UndoableBookCatalog</i>"]
    end

    subgraph DOMAIN["Domain"]
        direction LR
        MODELS["<b>models.py</b><br/><i>Book · инварианты</i>"]
        ERRORS["<b>errors.py</b><br/><i>CatalogError</i><br/><i>InvalidEntityError · DuplicateIdError</i><br/><i>EntityNotFoundError</i><br/><i>CorruptedFileError · UnsupportedVersionError</i>"]
    end

    subgraph INFRA["Infrastructure"]
        direction LR
        STORAGE["<b>storage.py</b><br/><i>JSON v2 save/load</i><br/><i>migration v1 → v2</i>"]
    end

    MAIN --> REPO
    MAIN --> STORAGE
    REPO --> MODELS
    REPO --> ERRORS
    STORAGE --> MODELS
    STORAGE --> ERRORS
    MODELS --> ERRORS

    classDef cli      fill:#4A90D9,stroke:#2C5F8A,color:#fff,rx:8
    classDef app      fill:#50B86C,stroke:#2F7A44,color:#fff,rx:8
    classDef domain   fill:#7B68EE,stroke:#4B3F8E,color:#fff,rx:8
    classDef infra    fill:#E8A33D,stroke:#A66E1F,color:#fff,rx:8

    class MAIN cli
    class REPO app
    class MODELS,ERRORS domain
    class STORAGE infra
```

### Поток данных
```mermaid
sequenceDiagram
    autonumber
    actor U as Пользователь
    participant M as __main__.py
    participant S as storage.py
    participant F as catalog.json
    participant R as BookCatalog

    rect rgba(74, 144, 217, 0.10)
    Note over M,R: find — сначала чтение файла, затем поиск
    U->>M: catalog find "War and Peace"
    M->>S: load() если catalog.json существует
    S->>F: read JSON v2
    F-->>S: данные
    S-->>M: BookCatalog
    M->>R: find(query)
    R-->>M: [Book, ...]
    M-->>U: вывод списка
    end

    rect rgba(80, 184, 108, 0.10)
    Note over M,F: seed — добавление и сохранение
    U->>M: catalog seed
    M->>R: add(book)
    M->>S: save(catalog)
    S->>F: write JSON v2
    end
```

### Структура каталогов
```text
src/
└── catalog/
    ├── __init__.py     # Пустой (импорты выполняются напрямую из подмодулей)
    ├── __main__.py       # CLI-раннер (seed, list, find, undo-demo) и обработка ошибок
    ├── errors.py         # Иерархия исключений домена и хранилища
    ├── models.py         # Доменная модель Book и инварианты
    ├── repository.py     # BookCatalog, индекс категорий, ReadOnlyCatalogView, UndoableBookCatalog
    └── storage.py        # Сохранение/загрузка JSON v2 и миграция v1 -> v2
tests/
├── test_models.py
├── test_repository.py
└── test_storage.py
```
