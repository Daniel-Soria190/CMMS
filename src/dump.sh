#!/bin/bash

OUTPUT_FILE="proyecto_completo_dump.txt"

# 1. Inicializar el archivo
echo "=========================================" > "$OUTPUT_FILE"
echo "DUMP DE PROYECTO: $(basename "$(pwd)")" >> "$OUTPUT_FILE"
echo "=========================================" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"

# 2. Estructura de carpetas
echo "--- ESTRUCTURA DEL PROYECTO ---" >> "$OUTPUT_FILE"
if command -v tree &> /dev/null; then
    tree -I ".git|__pycache__|.venv|venv|env|.vscode|.idea|build|dist" >> "$OUTPUT_FILE"
else
    find . -type d \( -name .git -o -name __pycache__ -o -name .venv -o -name venv -o -name env -o -name .vscode -o -name .idea \) -prune -o -print | sed -e 's;[^/]*/;|____;g;s;____|; |;g' >> "$OUTPUT_FILE"
fi

echo -e "\n=========================================\n" >> "$OUTPUT_FILE"
echo "--- CONTENIDO DE LOS ARCHIVOS ---" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"

# 3. Buscar recursivamente en todas las carpetas
# Filtramos primero lo que no queremos y procesamos el resto
find . \( -name .git -o -name __pycache__ -o -name .venv -o -name venv -o -name env -o -name .vscode -o -name .idea -o -name build -o -name dist \) -prune -o -type f -print0 | while IFS= read -r -d '' file; do

    # Ignorar este propio script y el archivo de salida
    if [[ "$file" == *"$0"* || "$file" == *"$OUTPUT_FILE"* ]]; then
        continue
    fi

    # Extraer la extensión del archivo
    ext="${file##*.}"

    # Filtrar solo las extensiones de texto que nos interesan
    case "$ext" in
        py|md|txt|json|yaml|yml|ini|cfg|toml|html|css)
            relative_path="${file#./}"

            echo "// FILE: $relative_path" >> "$OUTPUT_FILE"
            echo "// -----------------------------------------" >> "$OUTPUT_FILE"
            cat "$file" >> "$OUTPUT_FILE" 2>/dev/null
            echo -e "\n\n// =========================================\n" >> "$OUTPUT_FILE"
            ;;
        *)
            # Cualquier otra extensión (o archivos sin extensión) se ignora
            ;;
    esac
done

echo "¡Listo! Ahora sí debería haber recorrido todo. Revisa el archivo: $OUTPUT_FILE"
