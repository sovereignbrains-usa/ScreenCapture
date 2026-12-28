# ScreenCapture

Утилита в трее для Windows: скриншот выделенной области и запись области экрана со звуком.

- **PrtScn** — скриншот выделенной области: сохраняется в файл и копируется в буфер обмена.
- **Ctrl+PrtScn** — старт/стоп записи выделенной области (50 fps, x264, системный звук).
- Меню — правый клик по значку в трее, левый клик делает снимок. Папки, хоткеи и автозапуск — в «Настройках».
- Уведомления выключаются тумблером в меню. Ошибки показываются всегда.
- Проверка обновлений и установка новой версии — пункт меню «Проверить обновления».

Настройки и логи: `%APPDATA%\ScreenCapture\`.

## Сборка

Нужен Python 3.11+, `ffmpeg.exe` рядом с исходником и Inno Setup 6.

```powershell
pip install pyinstaller pystray pillow numpy soundcard
python -m PyInstaller --onedir --noconsole --icon icon.ico --add-data "Geist.ttf;." --name ScreenCapture capture.py
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
```

`ffmpeg.exe` внутрь не зашит — он должен лежать рядом с exe (установщик кладёт его сам).
Сборка только `--onedir`: в режиме `--onefile` приложение распаковывает себя в `%TEMP%\_MEI...`
при каждом запуске и после обновления падает с `Failed to load Python DLL`.
Установщик забирает всю папку `dist\ScreenCapture`.

## Релиз

Версия задаётся в `APP_VERSION` (`capture.py`) и `MyAppVersion` (`installer.iss`) — поднимать обе.
Собранный `ScreenCapture-Setup.exe` прикладывается к релизу на GitHub с тегом `vX.Y.Z`:
установленное приложение берёт обновления оттуда.
