# Собирает OchkiPC.exe в этой папке. Нужны Python 3.14 и uv.
Set-Location $PSScriptRoot
uvx --python 3.14 pyinstaller --onefile --windowed --noconfirm --name OchkiPC --icon icon.ico --add-data "icon.ico;." --distpath . ochki_pc.py
