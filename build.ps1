# Собирает VISOR.exe в этой папке. Нужны Python 3.14 и uv.
Set-Location $PSScriptRoot
uvx --python 3.14 --with segno==1.6.6 pyinstaller --onefile --windowed --noconfirm --name VISOR --icon visor.ico --add-data "visor.ico;." --distpath . visor.py
