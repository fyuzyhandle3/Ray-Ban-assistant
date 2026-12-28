# Собирает VISOR.exe в этой папке. Нужны Python 3.14 и uv.
Set-Location $PSScriptRoot
uvx --python 3.14 --with segno==1.6.6 pyinstaller --onefile --windowed --noconfirm --name VISOR --icon icon.ico --add-data "icon.ico;." --distpath . visor.py
