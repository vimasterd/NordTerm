# NordTerm

Нативное приложение для Linux: терминальные вкладки, удалённые сессии и мониторинг ресурсов. Python 3 + GTK 3 + VTE; без браузерного движка. Интерфейс организован в стиле MobaXterm: инструменты сверху, сессии слева, рабочие вкладки справа.

**Версия 0.1.1 — прототип, не полная замена MobaXterm.** Реальное покрытие и оставшаяся работа перечислены в [docs/FEATURES.md](docs/FEATURES.md). Проверки и ограничения сборок — в [docs/VALIDATION.md](docs/VALIDATION.md).

## Запуск из исходников

Ubuntu/Debian:

```sh
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91 openssh-client gvfs-backends
python3 -m nordterm
```

Fedora (на изменяемой системе):

```sh
sudo dnf install python3-gobject gtk3 vte291 openssh-clients gvfs
python3 -m nordterm
```

В immutable-дистрибутивах, включая Bazzite, предпочтительны готовые пакеты; не требуется менять системный образ ради исходников.

Дополнительные клиенты: `xfreerdp`, `vncviewer`, `picocom`, `Xephyr`, `ftp`, `telnet`, `rlogin`, `rsh`, `dig`, `tracepath`. При отсутствии клиента терминал показывает ошибку запуска. RDP/VNC открываются отдельными окнами. Пароли не пишутся в JSON: используйте ssh-agent, ключи или интерактивные запросы OpenSSH. Проверка host key и TLS не отключается.

## Работа

- **Session**: создать и сохранить профиль; двойной щелчок слева подключает его.
- **Ctrl+Shift+T/C/V/W**: новая вкладка / копирование / вставка / закрытие.
- **Monitoring**: CPU, RAM, диск домашнего каталога, load average; адрес `host:port` для TCP-проверок. Мониторинг обновляется раз в 2 секунды только на видимой вкладке, TCP — не чаще раза в 10 секунд.
- **Tunnels**: сначала выбрать SSH-профиль слева; типы L/R/D. Закрытие вкладки останавливает туннель.
- **Files**: локальный браузер либо SFTP выбранного SSH-профиля. Для GIO требуются GVfs и его SFTP backend. Ключи и gateway браузера задаются в `~/.ssh/config`.
- **Multi-exec**: отметить целевые терминалы и явно отправить команду.
- **Editor**: редактирование UTF-8; несохранённые изменения защищены запросом при закрытии.

Конфигурация: `$XDG_CONFIG_HOME/nordterm/sessions.json` (обычно `~/.config/nordterm/sessions.json`), права файла 0600, атомарная запись. Повреждённый файл не перезаписывается автоматически.

## Flatpak

Требуются `flatpak-builder`, GNOME SDK/Platform 49:

```sh
flatpak install flathub org.gnome.Sdk//49 org.gnome.Platform//49
./scripts/build-flatpak.sh
flatpak install --user dist/NordTerm.flatpak
flatpak run io.github.vimasterd.NordTerm
```

Терминал использует `flatpak-spawn --host`: это намеренный доступ к оболочке и утилитам хоста через `org.freedesktop.Flatpak`. Sandbox не является границей безопасности для команд пользователя. Разрешения: сеть, домашний каталог, X11/Wayland, графическое устройство. Метрики относятся к доступному окружению Linux; удалённый мониторинг CPU/RAM ещё не реализован.

## AppImage

Собирать в Ubuntu 22.04 x86_64 с `appimage-builder==1.1.0`, `packaging<22`, `lief<0.14`, `ruamel.yaml<0.18`, `patchelf`, `squashfs-tools`, `desktop-file-utils`, `libgdk-pixbuf2.0-bin`, `libglib2.0-bin`, `libgtk-3-bin`, `fakeroot`, `wget`, `file`, `gnupg2`, `zsync`, `libfuse2`:

```sh
./scripts/build-appimage.sh
chmod +x dist/NordTerm-*.AppImage
./dist/NordTerm-0.1.1-x86_64.AppImage
```

Если FUSE недоступен, распакуйте через `./dist/NordTerm-0.1.1-x86_64.AppImage --appimage-extract` и запустите `./squashfs-root/AppRun`. Рецепт включает Python, GTK и VTE. SSH/SFTP используют OpenSSH хоста (`openssh-clients` в Fedora, `openssh-client` в Ubuntu), чтобы соблюдать его криптополитику; дополнительные протокольные клиенты пока требуются отдельно. Поддержка ARM пока не подготовлена.

## Проверки

```sh
python3 -m unittest discover -s tests -v
xvfb-run -a python3 tests/gui_smoke.py
xvfb-run -a python3 scripts/benchmark.py
python3 tests/ssh_integration.py  # requires sshd, binds only to localhost
```

GUI smoke проверяет реальную команду в PTY, завершение дочернего процесса, метрики, копирование файлов и открытие редактора. Требуются GTK/VTE и Xvfb. Результаты удалённых соединений нельзя считать подтверждёнными этими локальными тестами.

Самопроверка готового пакета: `NordTerm.AppImage --self-test` или `flatpak run io.github.vimasterd.NordTerm --self-test` (нужен графический дисплей; можно использовать Xvfb).

## Исправления 0.1.1

- SSH/SFTP запускаются системным клиентом с очищенным от AppImage окружением. Устаревший OpenSSH из Ubuntu больше не читает криптополитику Fedora/Bazzite. Проверка ключей и криптополитики не отключается.
- Парольные запросы SSH остаются в PTY; GUI askpass не вызывается принудительно.
- Профили версии 0.1.0, ошибочно сохранённые как `local` с заполненным host, читаются как SSH. Файл не переписывается до обычного сохранения профилей. Новая форма по умолчанию выбирает SSH, а Local с host выдаёт ошибку вместо запуска локальной оболочки.
- Вкладки показывают протокол; код выхода отображается как 255, а не сырой wait status 65280.
- `--self-test` проверяет исполнение в PTY и разбор системной SSH-конфигурации; запускается отдельно от рабочего экземпляра NordTerm.

Перед обновлением закройте предыдущий экземпляр NordTerm. Иначе новый запуск может активировать старый процесс через single-instance механизм GTK.
