@echo off
chcp 65001 >nul
title AllPetCR - Cargar fotos recortadas 30-11
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python _cargar_fotos_editadas_en_servidor.py "C:\Users\Usuario\Desktop\GRUPO VAYRU\AllPet\Fotos recortadas 30-11"
pause
