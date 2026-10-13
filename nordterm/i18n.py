"""Small explicit catalogue; user data and server messages are never translated."""
import json
import os
from pathlib import Path

LANGUAGE = 'en'
RU = {}


def configure(root):
    global LANGUAGE
    try:
        language = json.loads((root / 'settings.json').read_text()).get('language')
    except (OSError, ValueError, AttributeError):
        language = None
    LANGUAGE = language if language in ('en', 'ru') else ('ru' if os.environ.get('LANG', '').startswith('ru') else 'en')


def tr(text):
    return RU.get(str(text), str(text)) if LANGUAGE == 'ru' else str(text)

RU.update({
    'NordTerm — Linux workspace': 'NordTerm — рабочее пространство Linux',
    '＋ Session': '＋ Сессия', '⌘ Terminal': '⌘ Терминал', '▥ Monitoring': '▥ Мониторинг',
    '⇄ Tunnels': '⇄ Туннели', 'Files': 'Файлы', 'Editor': 'Редактор', 'Multi-exec': 'Мультизапуск',
    'Macro': 'Макрос', 'Tools': 'Инструменты', 'SESSIONS': 'СЕССИИ', 'Filter sessions…': 'Поиск сессий…',
    'Delete selected session': 'Удалить выбранную сессию', 'Cancel': 'Отмена', 'OK': 'ОК',
    'New session': 'Новая сессия', 'Edit session': 'Изменить сессию', 'Name': 'Название',
    'Protocol': 'Протокол', 'Host / device': 'Адрес / устройство', 'User': 'Пользователь',
    'Port (0 = default)': 'Порт (0 = стандартный)', 'Identity file': 'Файл SSH-ключа',
    'SSH gateway': 'Промежуточный SSH-сервер', 'X11 forwarding': 'Перенаправление X11',
    'No': 'Нет', 'Yes': 'Да', 'Monitoring': 'Мониторинг', 'Connect': 'Подключиться',
    'Edit': 'Изменить', 'Duplicate': 'Дублировать', 'Delete': 'Удалить', ' (copy)': ' (копия)',
    'Close running sessions?': 'Закрыть работающие сессии?',
    'Processes in these terminals will receive SIGHUP.': 'Процессы в этих терминалах получат сигнал завершения SIGHUP.',
    'Discard unsaved text changes?': 'Отменить несохранённые изменения текста?',
    'Ready · native VTE · Ctrl+Shift+T new terminal': 'Готово · Ctrl+Shift+T — новый терминал',
    'Ready · Ctrl+Shift+T new terminal': 'Готово · Ctrl+Shift+T — новый терминал',
    'Select resources to monitor. Only checked resources are polled every 10 seconds.':
        'Выберите ресурсы. Каждые 10 секунд опрашиваются только отмеченные ресурсы.',
    'SSH metrics: Linux CPU, memory, root disk, total network RX/TX. Other protocols: TCP availability.':
        'По SSH: CPU, память, корневой диск и суммарный сетевой трафик Linux. Для других протоколов — доступность TCP.',
    'Waiting…': 'Ожидание…', 'Not monitored': 'Не отслеживается',
    'Add a remote session first': 'Сначала добавьте удалённую сессию',
    'Reachable': 'Доступен', 'Unavailable': 'Недоступен',
    'Metrics unavailable; connect via SSH or check server support': 'Метрики недоступны: подключитесь по SSH или проверьте поддержку на сервере',
    'Waiting for SSH login or metrics…': 'Ожидание входа по SSH или получения метрик…',
    'Disconnected': 'Отключено', 'Memory': 'Память', 'Disk /': 'Диск /',
    'Multi-execution': 'Мультизапуск', 'Execute': 'Выполнить',
    'Command to send to selected terminals': 'Команда для выбранных терминалов',
    'Run a command macro in current terminal': 'Выполнить макрос в текущем терминале',
    'Commands (use ; to separate)': 'Команды (разделитель — ;)',
    'Open text file': 'Открыть текстовый файл', 'Open': 'Открыть', 'Network tools': 'Сетевые инструменты',
    'Tool': 'Инструмент', 'Host': 'Адрес', 'Refresh': 'Обновить', 'Upload': 'Отправить',
    'Download': 'Скачать', 'Size': 'Размер', 'Loading…': 'Загрузка…', 'Folder': 'Папка',
    'Transferring…': 'Передача…', 'Upload file': 'Отправить файл', 'Download file': 'Скачать файл',
    'Select a file; directory transfer is not implemented': 'Выберите файл; передача папок пока не поддерживается',
    'Editor limit is 2 MiB': 'Редактор открывает файлы до 2 МиБ', 'Save': 'Сохранить', 'Saved': 'Сохранено',
    'Server files': 'Файлы сервера', 'Waiting for SSH login…': 'Ожидание входа по SSH…',
    'Connect to the server in the terminal first': 'Сначала подключитесь к серверу в терминале',
    'Working…': 'Выполнение…', 'SFTP unavailable or operation failed': 'SFTP недоступен или операция не выполнена',
    '{count} items': 'Элементов: {count}', 'Downloaded': 'Скачано',
    'SSH tunnels': 'SSH-туннели', 'SSH tunnel': 'SSH-туннель',
    'Local forwarding: local address:port → destination address:port through the selected SSH server.':
        'Локальный туннель: локальный адрес:порт → удалённый адрес:порт через выбранный SSH-сервер.',
    'Example: 127.0.0.1:5901 → localhost:5901. Destination localhost means the SSH server.':
        'Пример: 127.0.0.1:5901 → localhost:5901. Здесь удалённый localhost — сам SSH-сервер.',
    'Type': 'Тип', 'Listening address': 'Адрес прослушивания', 'Destination': 'Назначение',
    'SSH server': 'SSH-сервер', 'Status': 'Состояние', 'New tunnel': 'Новый туннель',
    'Start': 'Запустить', 'Stop': 'Остановить', 'Local forwarding': 'Локальный туннель',
    'Remote forwarding': 'Обратный туннель', 'SOCKS proxy': 'SOCKS-прокси', 'Session deleted': 'Сессия удалена',
    'Running / authenticating — see terminal': 'Запущен / вход — см. терминал', 'Stopped': 'Остановлен',
    'Add an SSH session first': 'Сначала добавьте SSH-сессию',
    'Stop the tunnel before editing': 'Остановите туннель перед изменением',
    'Listening port': 'Порт прослушивания', 'Destination address': 'Адрес назначения', 'Destination port': 'Порт назначения',
    'Local address': 'Локальный адрес', 'Local port': 'Локальный порт',
    'Remote address': 'Удалённый адрес', 'Remote port': 'Удалённый порт',
    'Remote listening address': 'Адрес на SSH-сервере', 'Remote listening port': 'Порт на SSH-сервере',
    'Local destination address': 'Адрес со стороны компьютера', 'Local destination port': 'Порт со стороны компьютера',
    'Local: connect to the local address and port. Traffic goes through SSH to the remote destination.':
        'Локальный: подключайтесь к локальному адресу и порту. Трафик пойдёт через SSH к удалённому адресу.',
    'Remote: the SSH server listens on the remote port and forwards to an address reachable from this computer.':
        'Обратный: SSH-сервер слушает удалённый порт и передаёт трафик на адрес, доступный с этого компьютера.',
    'SOCKS: set this local address and port as the SOCKS5 proxy in your application. No fixed destination.':
        'SOCKS: укажите локальный адрес и порт как SOCKS5-прокси в нужной программе. Фиксированный адрес назначения не нужен.',
    'A remote host requires SSH or another remote protocol. Local starts a shell on this computer.':
        'Для удалённого адреса выберите SSH или другой сетевой протокол. Local открывает оболочку этого компьютера.',
    'Monitoring is available for remote resources only': 'Мониторинг доступен только для удалённых ресурсов',
    'Unknown protocol': 'Неизвестный протокол', 'Session name is required': 'Укажите название',
    'Port must be between 1 and 65535': 'Порт должен быть от 1 до 65535',
    'Invalid host, username or gateway': 'Некорректный адрес, пользователь или промежуточный сервер',
    'Host or device is required': 'Укажите адрес или устройство',
    'Serial device must be under /dev/': 'Устройство должно находиться в /dev/',
    'Gateway currently supported only for SSH/SFTP': 'Промежуточный сервер поддерживается только для SSH/SFTP',
    'Select an SSH session for tunnels': 'Для туннеля выберите SSH-сессию',
    'Invalid tunnel type or listening port': 'Некорректный тип туннеля или порт прослушивания',
    'Invalid destination': 'Некорректный адрес назначения', 'Invalid listening address': 'Некорректный адрес прослушивания',
    'Repair sessions.json before saving; original data is preserved': 'Исправьте sessions.json перед сохранением; исходные данные сохранены',
    'Repair tunnels.json before saving; original data is preserved': 'Исправьте tunnels.json перед сохранением; исходные данные сохранены',
})

RU.update({
    'Local terminal': 'Локальный терминал', 'local': 'Локальная оболочка', 'Tunnel': 'Туннель',
    'Cannot load sessions: {error}. Original file was preserved.': 'Не удалось загрузить сессии: {error}. Исходный файл сохранён.',
    'Cannot start {command}: {error}': 'Не удалось запустить {command}: {error}',
    'Process exited: {code}': 'Процесс завершён: {code}',
    'Process terminated by signal {signal}': 'Процесс завершён сигналом {signal}',
})

RU.update({
    'System password storage is unavailable': 'Системное хранилище паролей недоступно',
    'Password was not saved': 'Пароль не сохранён', 'SSH authentication': 'Авторизация SSH',
    'Continue': 'Продолжить', 'Type yes to trust this host key': 'Введите yes, чтобы доверять этому ключу сервера',
    'Save password in system keyring': 'Сохранить пароль в системной связке ключей',
    'Password (blank = keep saved)': 'Пароль (пусто = оставить сохранённый)', 'Enter a password to save': 'Введите пароль для сохранения',
    'Destination refused connection: {host}:{port}': 'Назначение отклонило соединение: {host}:{port}',
    'Connection failed': 'Не удалось подключиться', 'Running': 'Работает', 'Connecting…': 'Подключение…',
    'Select a tunnel to see connection details': 'Выберите туннель для просмотра подробностей подключения',
    'Hide sidebar': 'Скрыть панель', 'Sessions': 'Сессии', 'Connect to a server to browse files': 'Подключитесь к серверу для просмотра файлов',
    'Parent folder': 'Родительская папка', 'View file': 'Просмотр файла', 'Edit file': 'Редактирование файла',
    'File operation failed': 'Не удалось выполнить операцию с файлом', 'Save to server': 'Сохранить на сервер', 'Saving…': 'Сохранение…',
    'File changed on server; reopen before saving': 'Файл изменился на сервере. Откройте его заново перед сохранением',
    'Selected resources are monitored in the background, even with all terminal tabs closed.':
        'Отмеченные ресурсы отслеживаются в фоне, даже когда все терминальные вкладки закрыты.',
    'Monitor': 'Опрос', 'Resource': 'Ресурс', 'Availability': 'Доступность', 'Updated': 'Обновлено',
    'CPU and network rates appear after two samples. RX/TX are measured on the server.':
        'CPU и скорости появляются после двух замеров. Приём и отдача измеряются на сервере.',
    'Authenticate / reconnect': 'Авторизация / переподключение', 'No connection errors': 'Ошибок подключения нет',
    'SSH login required': 'Нужен вход SSH', 'Metrics require SSH': 'Для метрик требуется SSH',
})

RU.update({'↓ Receive': '↓ Приём', '↑ Send': '↑ Отдача', 'Metrics unavailable': 'Метрики недоступны'})

RU.update({'Binary files cannot be edited': 'Двоичный файл нельзя открыть в текстовом редакторе'})

RU.update({
    'Settings': 'Настройки', 'Password storage': 'Хранение паролей', 'System keyring': 'Системная связка ключей',
    'Encrypted vault with master password': 'Зашифрованное хранилище с мастер-паролем',
    'Save password': 'Сохранить пароль', 'Master password': 'Мастер-пароль',
    'Repeat master password': 'Повторите мастер-пароль', 'Create master password': 'Создать мастер-пароль',
    'Unlock password vault': 'Открыть хранилище паролей', 'Password vault is locked': 'Хранилище паролей закрыто',
    'Wrong master password or damaged vault': 'Неверный мастер-пароль или повреждённое хранилище',
    'Passwords must match and contain at least 10 characters': 'Пароли должны совпадать и содержать не менее 10 символов',
    'Master password protects saved passwords on this computer. It cannot be recovered.':
        'Мастер-пароль защищает сохранённые пароли на этом компьютере. Восстановить его нельзя.',
    'Existing passwords stay in their original storage. Re-save session passwords after switching. Unlock the master vault once per application launch.':
        'Прежние пароли остаются в исходном хранилище. После переключения сохраните пароли сессий заново. Мастер-пароль вводится один раз за запуск программы.',
    'Back': 'Назад', 'Check destination': 'Проверить назначение', 'Checking destination…': 'Проверка назначения…',
    'Destination check failed': 'Не удалось проверить назначение',
    'Start the tunnel and wait for SSH login first': 'Сначала запустите туннель и дождитесь входа по SSH',
    'Select a tunnel and click Check destination to test the service behind it.':
        'Выберите туннель и нажмите «Проверить назначение», чтобы проверить доступность службы за ним.',
    'Destination accepts TCP connections': 'Назначение принимает TCP-соединения',
    'Destination is unavailable': 'Назначение недоступно',
    'Keep the original HTTP/HTTPS scheme and panel path in your browser.':
        'В браузере сохраните исходный протокол HTTP/HTTPS и путь к панели.',
    'The address is resolved on the SSH server. Check the panel port, IPv4/IPv6 binding and Docker port publishing. NordTerm does not change server settings.':
        'Адрес проверяется на SSH-сервере. Проверьте порт панели, адрес привязки IPv4/IPv6 и проброс порта Docker. NordTerm не меняет настройки сервера.',
    'SOCKS destinations are chosen by the client application.': 'Назначение SOCKS выбирает клиентское приложение.',
})

RU.update({'SSH connected': 'SSH подключён',
    'Browser: http(s)://{host}:{port}/ + original panel path. Destination on SSH server: {destination}:{remote_port}.':
        'Браузер: http(s)://{host}:{port}/ + прежний путь панели. Назначение на SSH-сервере: {destination}:{remote_port}.'})

RU.update({
    'Find': 'Найти', 'Replace with': 'Заменить на', 'Previous': 'Назад', 'Next': 'Далее',
    'Replace': 'Заменить', 'Replace all': 'Заменить всё', 'No matches': 'Совпадений нет',
    'Replaced: {count}': 'Заменено: {count}', 'Cursors: {count} · Esc to finish': 'Курсоров: {count} · Esc для завершения',
    'Unlock automatically on this computer': 'Разблокировать автоматически на этом компьютере',
    'The local unlock key is protected by your Linux account. A copied vault still needs its master password.':
        'Локальный ключ разблокировки защищён вашей учётной записью Linux. Для переноса хранилища по-прежнему нужен мастер-пароль.',
    'Change master password': 'Изменить мастер-пароль', 'Current master password': 'Текущий мастер-пароль',
    'New master password': 'Новый мастер-пароль', 'Master password changed': 'Мастер-пароль изменён',
    'Existing passwords stay in their original storage. Re-save session passwords after switching.':
        'Прежние пароли остаются в исходном хранилище. После переключения сохраните пароли сессий заново.',
})

RU.update({
    'RDP password must be at most 512 bytes without line breaks': 'Пароль RDP должен быть не длиннее 512 байт и не содержать переводов строк',
    'Active connections will be closed.': 'Активные подключения будут закрыты.',
    'Domain': 'Домен', 'Share clipboard': 'Общий буфер обмена', 'Redirect printers': 'Перенаправлять принтеры',
    'User is required': 'Введите имя пользователя', 'Invalid RDP user or domain': 'Некорректный пользователь или домен RDP',
    'RDP authentication': 'Авторизация RDP', 'Reconnect': 'Переподключиться', 'Connected': 'Подключено',
    'Connection details': 'Подробности подключения', 'Verify the RDP server certificate': 'Проверьте сертификат сервера RDP',
    'Remember this certificate': 'Запомнить этот сертификат',
    'RDP connection failed. See connection details.': 'Ошибка RDP. См. подробности подключения.',
    'The bundled RDP client is missing. Reinstall NordTerm.': 'Встроенный клиент RDP отсутствует. Переустановите NordTerm.',
    'Embedded RDP requires X11 or XWayland. Restart NordTerm with GDK_BACKEND=x11.': 'Для встроенного RDP нужен X11 или XWayland. Перезапустите NordTerm с GDK_BACKEND=x11.',
    'This field is required': 'Заполните это поле',
    'Coming later': 'Позже', 'This protocol is planned for a future version': 'Этот протокол запланирован для будущей версии',
    'Host': 'Адрес сервера', 'Port': 'Порт', 'Serial device': 'Последовательный порт', 'Choose device': 'Выбрать порт',
    'Baud rate': 'Скорость, бод', 'Data bits': 'Биты данных', 'Stop bits': 'Стоп-биты', 'Parity': 'Чётность',
    'Flow control': 'Управление потоком', 'none': 'Нет', 'even': 'Чётная', 'odd': 'Нечётная',
    'mark': 'Маркер (1)', 'space': 'Пробел (0)', 'hardware': 'Аппаратное RTS/CTS', 'software': 'Программное XON/XOFF',
    'Looking for serial devices…': 'Поиск последовательных портов…',
    'Select a device or enter its /dev/ path.': 'Выберите порт из списка или введите путь /dev/ вручную.',
    'No serial devices found. Enter the /dev/ path manually.': 'Порты не найдены. Можно ввести путь /dev/ вручную.',
    'Unsupported baud rate': 'Неподдерживаемая скорость передачи', 'Invalid serial settings': 'Некорректные параметры последовательного порта',
    'Serial device must be under /dev/': 'Устройство последовательного порта должно находиться в /dev/',
})

RU.update({'Sidebar': 'Боковая панель', 'Full screen': 'На весь экран', 'Exit full screen': 'Выйти из полного экрана'})
