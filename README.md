# NeuralDeck

Десктопный клиент (Windows, PyQt6) для локальных ИИ-моделей через **opencode.exe**:
чат с моделями, сессии, вложения файлов, подключение к хабу/Telegram и безопасное
редактирование файлов проекта локальным ИИ.

## Возможности

- Локальный ИИ в приоритете: запуск `opencode run` рядом лежащего `opencode.exe`
  (fallback — хаб и Groq, если настроены).
- Редактирование файлов: при разрешённых правках ИИ работает только внутри рабочей
  папки проекта (`external_directory=deny`, bash запрещён, `--standalone`), перед
  правками делается резервная копия, после — diff с кнопкой «Откатить правки».
  Задачи с хаба/Telegram подтверждаются пользователем перед выполнением.
- Автообновления с GitHub Releases (проверка sha256 скачанного exe, безопасная
  установка со старым файлом в `.bak`).
- Дизайн «Aurora»: тёмная тема, акценты cyan→indigo/violet/pink, 4 цветовые схемы.

## Запуск

1. Скачайте `NeuralDeck.exe` из [Releases](https://github.com/bymerkirill-cyber/NeuralDeck/releases/latest).
2. Положите рядом `opencode.exe`.
3. Запустите `NeuralDeck.exe`. При первом старте можно пропустить подключение к хабу
   и работать полностью локально.

Настройки и история хранятся рядом с exe: `config.json`, `chats.json`
(в репозиторий не попадают, см. `.gitignore`).

## Сборка из исходников

```powershell
pip install -r requirements.txt
pyinstaller --noconfirm NeuralDeck.spec
# результат: dist\NeuralDeck.exe
```

## Обновления

Приложение проверяет
`https://api.github.com/repos/bymerkirill-cyber/NeuralDeck/releases/latest`:
если тег релиза новее текущей версии, предлагает скачать `NeuralDeck.exe`,
проверяет его sha256 (из digest релиза или manifest `version.json`) и только
после успешной проверки заменяет файл.
