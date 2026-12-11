#!/usr/bin/env bash
# BasiCAM CNC @VERSION@ for Linux x86-64: self-extracting installer (made by packaging/build_packages.py).
#
#   ./BasiCAM-CNC-@VERSION@-linux-x64.run              ask step by step, in the language chosen first
#   ./BasiCAM-CNC-@VERSION@-linux-x64.run --yes [...]  ask nothing (accepts the GPL-3.0 license)
#
#   --lang CODE       en-US en-GB de-DE es-ES fr-FR it-IT pt-BR ja-JP
#   --dir FOLDER      where to install
#   --edition NAME    standard (Python) or rust (standard plus the native engine)
#   --no-menu         no entry in the application menu        --desktop   icon on the desktop
#   --no-command      no "basicam-cnc" command                --text      plain text questions, no dialogs
#   --help
#
# Nothing is unpacked and no folder is created before the summary has been confirmed.
set -u
VERSION="@VERSION@"
NAME="BasiCAM CNC"
ID="basicam-cnc"
LANGS=(en-US en-GB de-DE es-ES fr-FR it-IT pt-BR ja-JP)
LANG_NAMES=("English (US)" "English (UK)" "Deutsch" "Español" "Français" "Italiano" "Português (Brasil)" "日本語")

# one row per text: key, English, Deutsch, Español, Français, Italiano, Português, 日本語
texts() {
cat <<'TEXTS'
title|BasiCAM CNC Setup|BasiCAM CNC Installation|Instalación de BasiCAM CNC|Installation de BasiCAM CNC|Installazione di BasiCAM CNC|Instalação do BasiCAM CNC|BasiCAM CNC セットアップ
welcome|This will install BasiCAM CNC %s on this computer. Nothing is changed until you confirm the summary at the end.|BasiCAM CNC %s wird auf diesem Computer installiert. Es wird nichts geändert, bevor Sie am Ende die Zusammenfassung bestätigen.|Se instalará BasiCAM CNC %s en este equipo. No se cambia nada hasta que confirme el resumen final.|BasiCAM CNC %s va être installé sur cet ordinateur. Rien n'est modifié avant la confirmation du récapitulatif.|BasiCAM CNC %s verrà installato su questo computer. Nulla viene modificato prima della conferma del riepilogo finale.|O BasiCAM CNC %s será instalado neste computador. Nada é alterado antes de você confirmar o resumo no final.|BasiCAM CNC %s をこのコンピューターにインストールします。最後の概要を確認するまで何も変更されません。
license|License (GPL-3.0)|Lizenz (GPL-3.0)|Licencia (GPL-3.0)|Licence (GPL-3.0)|Licenza (GPL-3.0)|Licença (GPL-3.0)|ライセンス (GPL-3.0)
accept|Do you accept the license?|Nehmen Sie die Lizenz an?|¿Acepta la licencia?|Acceptez-vous la licence ?|Accetti la licenza?|Você aceita a licença?|ライセンスに同意しますか?
agree|I accept the license|Ich nehme die Lizenz an|Acepto la licencia|J'accepte la licence|Accetto la licenza|Aceito a licença|ライセンスに同意します
folder|Install folder|Installationsordner|Carpeta de instalación|Dossier d'installation|Cartella di installazione|Pasta de instalação|インストール先フォルダー
badfolder|This folder cannot be used: it is not writable, not an absolute path, or holds other files.|Dieser Ordner kann nicht verwendet werden: nicht beschreibbar, kein vollständiger Pfad, oder er enthält andere Dateien.|No se puede usar esta carpeta: no se puede escribir, no es una ruta absoluta o contiene otros archivos.|Ce dossier ne peut pas être utilisé : pas d'accès en écriture, chemin non absolu, ou il contient d'autres fichiers.|Questa cartella non può essere usata: non è scrivibile, non è un percorso assoluto o contiene altri file.|Esta pasta não pode ser usada: sem permissão de escrita, caminho não absoluto ou contém outros arquivos.|このフォルダーは使用できません: 書き込み不可、絶対パスでない、または他のファイルが含まれています。
space|There is not enough free space: %s MB are needed.|Nicht genug freier Speicherplatz: %s MB werden benötigt.|No hay suficiente espacio libre: se necesitan %s MB.|Espace libre insuffisant : %s Mo sont nécessaires.|Spazio libero insufficiente: servono %s MB.|Não há espaço livre suficiente: são necessários %s MB.|空き容量が不足しています: %s MB 必要です。
engine|Edition: both have the same features and open the same projects|Ausgabe: beide haben dieselben Funktionen und öffnen dieselben Projekte|Edición: ambas tienen las mismas funciones y abren los mismos proyectos|Édition : les deux ont les mêmes fonctions et ouvrent les mêmes projets|Edizione: entrambe hanno le stesse funzioni e aprono gli stessi progetti|Edição: ambas têm as mesmas funções e abrem os mesmos projetos|エディション: 機能は同じで、同じプロジェクトを開けます
standard|Standard (Python)|Standard (Python)|Estándar (Python)|Standard (Python)|Standard (Python)|Padrão (Python)|標準 (Python)
rust|Rust expansion: standard plus the native engine|Rust-Erweiterung: Standard plus native Engine|Expansión Rust: estándar más el motor nativo|Extension Rust : standard plus moteur natif|Espansione Rust: standard più motore nativo|Expansão Rust: padrão mais o motor nativo|Rust 拡張: 標準とネイティブエンジン
shortcuts|Shortcuts|Verknüpfungen|Accesos directos|Raccourcis|Collegamenti|Atalhos|ショートカット
menu|Entry in the application menu|Eintrag im Anwendungsmenü|Entrada en el menú de aplicaciones|Entrée dans le menu des applications|Voce nel menu applicazioni|Entrada no menu de aplicativos|アプリケーションメニューに追加
desktop|Icon on the desktop|Symbol auf dem Schreibtisch|Icono en el escritorio|Icône sur le bureau|Icona sul desktop|Ícone na área de trabalho|デスクトップにアイコンを作成
command|Command "basicam-cnc" in %s|Befehl "basicam-cnc" in %s|Comando "basicam-cnc" en %s|Commande "basicam-cnc" dans %s|Comando "basicam-cnc" in %s|Comando "basicam-cnc" em %s|%s にコマンド "basicam-cnc" を追加
ready|Ready to install|Bereit zur Installation|Listo para instalar|Prêt à installer|Pronto per l'installazione|Pronto para instalar|インストールの準備完了
language|Program language|Programmsprache|Idioma del programa|Langue du programme|Lingua del programma|Idioma do programa|プログラムの言語
goon|Install now?|Jetzt installieren?|¿Instalar ahora?|Installer maintenant ?|Installare ora?|Instalar agora?|今すぐインストールしますか?
working|Unpacking...|Wird entpackt...|Desempaquetando...|Extraction...|Estrazione...|Descompactando...|展開しています...
damaged|The installer is damaged. Download it again.|Das Installationsprogramm ist beschädigt. Bitte erneut herunterladen.|El instalador está dañado. Descárguelo de nuevo.|L'installateur est endommagé. Téléchargez-le à nouveau.|Il programma di installazione è danneggiato. Scaricalo di nuovo.|O instalador está danificado. Baixe-o novamente.|インストーラーが壊れています。もう一度ダウンロードしてください。
failed|The installation failed.|Die Installation ist fehlgeschlagen.|La instalación ha fallado.|L'installation a échoué.|Installazione non riuscita.|A instalação falhou.|インストールに失敗しました。
done|BasiCAM CNC is installed. Start it from the application menu or with: %s|BasiCAM CNC ist installiert. Start über das Anwendungsmenü oder mit: %s|BasiCAM CNC está instalado. Inícielo desde el menú de aplicaciones o con: %s|BasiCAM CNC est installé. Lancez-le depuis le menu des applications ou avec : %s|BasiCAM CNC è installato. Avvialo dal menu applicazioni o con: %s|O BasiCAM CNC está instalado. Inicie-o pelo menu de aplicativos ou com: %s|BasiCAM CNC がインストールされました。アプリケーションメニューまたは次のコマンドで起動します: %s
remove|To remove it, run: %s|Zum Entfernen: %s|Para desinstalarlo, ejecute: %s|Pour le désinstaller, lancez : %s|Per rimuoverlo, esegui: %s|Para remover, execute: %s|削除するには次を実行します: %s
xcb|Install the package libxcb-cursor0 (xcb-util-cursor) first: the window cannot open without it.|Bitte zuerst das Paket libxcb-cursor0 (xcb-util-cursor) installieren: ohne es öffnet sich kein Fenster.|Instale antes el paquete libxcb-cursor0 (xcb-util-cursor): sin él no se abre la ventana.|Installez d'abord le paquet libxcb-cursor0 (xcb-util-cursor) : la fenêtre ne peut pas s'ouvrir sans lui.|Installa prima il pacchetto libxcb-cursor0 (xcb-util-cursor): senza, la finestra non si apre.|Instale antes o pacote libxcb-cursor0 (xcb-util-cursor): sem ele a janela não abre.|先にパッケージ libxcb-cursor0 (xcb-util-cursor) をインストールしてください。これがないとウィンドウを開けません。
serial|To use a machine on USB, your user needs access to serial ports (group %s).|Für eine Maschine am USB-Anschluss braucht Ihr Benutzer Zugriff auf serielle Anschlüsse (Gruppe %s).|Para usar una máquina por USB, su usuario necesita acceso a los puertos serie (grupo %s).|Pour une machine en USB, votre utilisateur doit avoir accès aux ports série (groupe %s).|Per usare una macchina via USB, l'utente deve avere accesso alle porte seriali (gruppo %s).|Para usar uma máquina por USB, seu usuário precisa de acesso às portas seriais (grupo %s).|USB 接続の機械を使うには、シリアルポートへのアクセス権 (グループ %s) が必要です。
cancelled|Cancelled. Nothing was changed.|Abgebrochen. Es wurde nichts geändert.|Cancelado. No se ha cambiado nada.|Annulé. Rien n'a été modifié.|Annullato. Nulla è stato modificato.|Cancelado. Nada foi alterado.|キャンセルしました。変更はありません。
yes|Yes|Ja|Sí|Oui|Sì|Sim|はい
no|No|Nein|No|Non|No|Não|いいえ
number|Number|Nummer|Número|Numéro|Numero|Número|番号
TEXTS
}

code="" dir="" edition="" yes=0 menu=1 desktop=0 command=1 text_only=0
usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; }
need() { [ $# -ge 2 ] || { echo "$1 needs a value" >&2; exit 2; }; }
while [ $# -gt 0 ]; do
    case "$1" in
        --lang) need "$@"; code="$2"; shift ;;
        --dir) need "$@"; dir="$2"; shift ;;
        --edition) need "$@"; edition="$2"; shift ;;
        --yes|-y) yes=1 ;;
        --no-menu) menu=0 ;;
        --desktop) desktop=1 ;;
        --no-command) command=0 ;;
        --text) text_only=1 ;;
        --help|-h) usage; exit 0 ;;
        *) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
done
case "$edition" in ""|standard|rust) ;; *) echo "--edition is standard or rust" >&2; exit 2 ;; esac
case " ${LANGS[*]} " in *" ${code:-en-US} "*) ;; *) echo "--lang is one of: ${LANGS[*]}" >&2; exit 2 ;; esac
[ "$(uname -s)/$(uname -m)" = "Linux/x86_64" ] || { echo "$NAME needs 64-bit Linux (x86-64)." >&2; exit 1; }

# ------------------------------------------------------------------ texts and questions
TABLE="$(texts)"
column() { case "$code" in de-*) echo 3 ;; es-*) echo 4 ;; fr-*) echo 5 ;; it-*) echo 6 ;; pt-*) echo 7 ;; ja-*) echo 8 ;; *) echo 2 ;; esac; }
say() {  # say KEY [value]: the text in the chosen language
    local row
    row="$(printf '%s\n' "$TABLE" | awk -F'|' -v k="$1" -v c="$(column)" '$1 == k { print $c; exit }')"
    printf '%s' "${row//%s/"${2:-}"}"
}

ui=plain
if [ "$yes" = 0 ]; then
    if [ "$text_only" = 0 ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v zenity >/dev/null 2>&1; then
        ui=zenity
    elif ! [ -t 0 ] && [ -z "${BASICAM_SETUP_STDIN:-}" ]; then
        echo "No terminal to ask in. Use --yes with --lang, --dir and --edition (see --help)." >&2
        exit 2
    elif [ "$text_only" = 0 ] && command -v whiptail >/dev/null 2>&1; then
        ui=whiptail
    fi
fi

cancel() {
    case "$ui" in
        zenity) zenity --info --title "$(say title)" --text "$(say cancelled)" --width 380 2>/dev/null ;;
        *) echo; say cancelled; echo ;;
    esac
    exit 1
}
tell() {  # tell info|error TEXT
    case "$ui" in
        zenity) zenity "--$1" --no-markup --title "$(say title)" --text "$2" --width 520 2>/dev/null ;;
        whiptail) whiptail --title "$(say title)" --msgbox "$2" 18 76 ;;
        *) if [ "$1" = error ]; then printf '%s\n' "$2" >&2; else printf '\n%s\n' "$2"; fi ;;
    esac
}
confirm() {  # confirm HEADING TEXT
    local a
    case "$ui" in
        zenity) zenity --question --no-markup --title "$(say title)" --text "$1"$'\n\n'"$2" --ok-label "$(say yes)" --cancel-label "$(say no)" --width 560 2>/dev/null ;;
        whiptail) whiptail --title "$1" --yes-button "$(say yes)" --no-button "$(say no)" --yesno "$2" 22 76 ;;
        *)
            printf '\n== %s ==\n%s\n[1] %s  [2] %s: ' "$1" "$2" "$(say yes)" "$(say no)"
            read -r a || cancel
            [ "$a" = 1 ] ;;
    esac
}
choose() {  # choose HEADING DEFAULT KEY LABEL [KEY LABEL...]: the key on stdout
    local heading="$1" default="$2" rows=() keys=() n=0 at=1 a
    shift 2
    case "$ui" in
        zenity)
            while [ $# -gt 0 ]; do
                if [ "$1" = "$default" ]; then rows+=(TRUE "$1" "$2"); else rows+=(FALSE "$1" "$2"); fi
                shift 2
            done
            zenity --list --radiolist --title "$(say title)" --text "$heading" --column "" --column key --column "" --hide-column 2 \
                --print-column 2 --hide-header --width 560 --height 400 "${rows[@]}" 2>/dev/null ;;
        whiptail) whiptail --title "$(say title)" --notags --default-item "$default" --menu "$heading" 20 76 9 "$@" 3>&1 1>&2 2>&3 ;;
        *)
            printf '\n== %s ==\n' "$heading" >&2
            while [ $# -gt 0 ]; do
                n=$((n + 1))
                keys+=("$1")
                [ "$1" = "$default" ] && at=$n
                printf '  [%d] %s\n' "$n" "$2" >&2
                shift 2
            done
            while :; do
                printf '%s [%d]: ' "$(say number)" "$at" >&2
                read -r a || return 1
                a="${a:-$at}"
                case "$a" in *[!0-9]*) continue ;; esac
                [ "$a" -ge 1 ] && [ "$a" -le "$n" ] && break
            done
            printf '%s' "${keys[$((a - 1))]}" ;;
    esac
}
ask_folder() {
    local a
    case "$ui" in
        zenity) zenity --entry --title "$(say title)" --text "$(say folder)" --entry-text "$1" --width 560 2>/dev/null ;;
        whiptail) whiptail --title "$(say title)" --inputbox "$(say folder)" 10 76 "$1" 3>&1 1>&2 2>&3 ;;
        *)
            printf '\n== %s ==\n[%s]: ' "$(say folder)" "$1" >&2
            read -r a || return 1
            printf '%s' "${a:-$1}" ;;
    esac
}

# ------------------------------------------------------------------ the two archives behind this script
program_bytes=@PROGRAM_BYTES@
rust_bytes=@RUST_BYTES@
program_sum="@PROGRAM_SHA256@"
rust_sum="@RUST_SHA256@"
unpacked_mb=@UNPACKED_MB@
self="$(readlink -f "$0")"
program_at=$(($(stat -c %s "$self") - program_bytes - rust_bytes + 1))
program_archive() { tail -c "+$program_at" "$self" | head -c "$program_bytes"; }
rust_archive() { tail -c "$rust_bytes" "$self"; }

# ------------------------------------------------------------------ places
if [ "$(id -u)" = 0 ]; then
    default_dir="/opt/$ID" apps=/usr/share/applications icons=/usr/share/icons/hicolor/256x256/apps bin=/usr/local/bin config=/etc/xdg
else
    data="${XDG_DATA_HOME:-$HOME/.local/share}"
    default_dir="$HOME/.local/opt/$ID" apps="$data/applications" icons="$data/icons/hicolor/256x256/apps" bin="$HOME/.local/bin"
    config="${XDG_CONFIG_HOME:-$HOME/.config}"
fi
existing() {  # the nearest folder on the way up that exists
    local up="$1"
    while [ ! -e "$up" ]; do up="$(dirname "$up")"; done
    printf '%s' "$up"
}
usable() {  # an absolute path, writable, and new, empty or holding an earlier install
    local up
    case "$1" in /*) ;; *) return 1 ;; esac
    case "$1" in *$'\n'*|*\"*|*\\*|*\`*|*\$*|*%*) return 1 ;; esac
    [ "$(readlink -m "$1")" != / ] || return 1
    up="$(existing "$1")"
    [ -d "$up" ] && [ -w "$up" ] || return 1
    [ ! -e "$1" ] || [ -z "$(ls -A "$1")" ] || [ -f "$1/.basicam-install" ]
}
room() { [ "$(df -Pm "$(existing "$1")" | awk 'NR == 2 { print $4 }')" -gt "$unpacked_mb" ]; }

# ------------------------------------------------------------------ the questions
if [ "$yes" = 0 ]; then
    if [ -z "$code" ]; then
        rows=() default=en-US
        for i in "${!LANGS[@]}"; do
            rows+=("${LANGS[$i]}" "${LANG_NAMES[$i]}")
            case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in "${LANGS[$i]/-/_}"*) default="${LANGS[$i]}" ;; esac
        done
        code="$(choose "Language · Sprache · Idioma · Langue · Lingua · 言語" "$default" "${rows[@]}")"
        [ -n "$code" ] || { code=en-US; cancel; }
    fi
    tell info "$(say welcome "$VERSION")" || cancel
    license="$(program_archive | tar -xzO ./LICENSE 2>/dev/null)" || true
    [ -n "$license" ] || { tell error "$(say damaged)"; exit 1; }
    case "$ui" in
        zenity) printf '%s' "$license" | zenity --text-info --title "$(say license)" --checkbox "$(say agree)" --width 720 --height 520 2>/dev/null || cancel ;;
        whiptail)
            whiptail --title "$(say license)" --scrolltext --msgbox "$license" 24 84 || cancel
            confirm "$(say license)" "$(say accept)" || cancel ;;
        *)
            if [ -t 0 ]; then printf '%s\n' "$license" | ${PAGER:-more}; else printf '%s\n' "$license"; fi
            confirm "$(say license)" "$(say accept)" || cancel ;;
    esac
    [ -n "$dir" ] || dir="$default_dir"
    while :; do
        dir="$(ask_folder "$dir")" || cancel
        case "$dir" in "~"/*) dir="$HOME/${dir#\~/}" ;; esac
        if ! usable "$dir"; then
            tell error "$(say badfolder)"
        elif ! room "$dir"; then
            tell error "$(say space "$unpacked_mb")"
        else
            break
        fi
    done
    edition="$(choose "$(say engine)" "${edition:-standard}" standard "$(say standard)" rust "$(say rust)")"
    [ -n "$edition" ] || cancel
    if confirm "$(say shortcuts)" "$(say menu)?"; then menu=1; else menu=0; fi
    if confirm "$(say shortcuts)" "$(say desktop)?"; then desktop=1; else desktop=0; fi
    if confirm "$(say shortcuts)" "$(say command "$bin")?"; then command=1; else command=0; fi
    for i in "${!LANGS[@]}"; do [ "${LANGS[$i]}" = "$code" ] && language_name="${LANG_NAMES[$i]}"; done
    mark() { if [ "$1" = 1 ]; then say yes; else say no; fi; }
    confirm "$(say ready)" "$(say folder):
    $dir
$(say language):
    $language_name
$(say "$edition")
$(say menu): $(mark "$menu")
$(say desktop): $(mark "$desktop")
$(say command "$bin"): $(mark "$command")

$(say goon)" || cancel
    write_language=1
else
    write_language=0
    [ -n "$code" ] && write_language=1  # an unattended update keeps the language set in the program
    code="${code:-en-US}" dir="${dir:-$default_dir}" edition="${edition:-standard}"
    usable "$dir" || { printf '%s %s\n' "$(say badfolder)" "$dir" >&2; exit 1; }
    room "$dir" || { printf '%s\n' "$(say space "$unpacked_mb")" >&2; exit 1; }
fi

# ------------------------------------------------------------------ install
say working
echo
if [ "$(program_archive | sha256sum | cut -d' ' -f1)" != "$program_sum" ] || [ "$(rust_archive | sha256sum | cut -d' ' -f1)" != "$rust_sum" ]; then
    tell error "$(say damaged)"
    exit 1
fi
stop() { tell error "$(say failed) $1"; exit 1; }
if [ -f "$dir/uninstall.sh" ] && [ -f "$dir/.basicam-install" ]; then
    bash "$dir/uninstall.sh" --yes >/dev/null || stop "$dir/uninstall.sh"  # the files of the earlier version only
fi
mkdir -p "$dir" || stop "$dir"
dir="$(cd "$dir" && pwd -P)"
list="$dir/.basicam-install"
{ echo "BasiCAM CNC $VERSION $edition"; program_archive | tar -tzf - | sed -n 's|^\./\(..*\)|\1|p'; } > "$list" || stop "$list"
program_archive | tar -xzf - -C "$dir" --no-same-owner || stop "$dir"
if [ "$edition" = rust ]; then
    mkdir -p "$dir/accelerator"
    rust_archive | tar -xzf - -C "$dir/accelerator" --no-same-owner || stop "$dir/accelerator"
    { echo accelerator/; rust_archive | tar -tzf - | sed -n 's|^\./\(..*\)|accelerator/\1|p'; } >> "$list"
fi
chmod 755 "$dir/$ID" "$dir/uninstall.sh"

made=()
entry() {
    printf '[Desktop Entry]\nType=Application\nName=%s\nComment=CAD/CAM and GRBL machine control\nExec="%s/%s"\nIcon=%s\nTerminal=false\nCategories=Graphics;Engineering;\nStartupWMClass=%s\n' \
        "$NAME" "$dir" "$ID" "$dir/icon.png" "$ID"
}
if [ "$menu" = 1 ]; then
    mkdir -p "$apps" "$icons"
    entry > "$apps/$ID.desktop" && made+=("$apps/$ID.desktop")
    cp "$dir/icon.png" "$icons/$ID.png" && made+=("$icons/$ID.png")
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1
fi
if [ "$desktop" = 1 ]; then
    place="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
    if [ -d "$place" ]; then
        entry > "$place/$ID.desktop" && chmod 755 "$place/$ID.desktop" && made+=("$place/$ID.desktop")
        command -v gio >/dev/null 2>&1 && gio set "$place/$ID.desktop" metadata::trusted true >/dev/null 2>&1
    fi
fi
if [ "$command" = 1 ] && { [ ! -e "$bin/$ID" ] || [ -L "$bin/$ID" ]; }; then
    mkdir -p "$bin" && ln -sfn "$dir/$ID" "$bin/$ID" && made+=("$bin/$ID")
fi
if [ "${#made[@]}" -gt 0 ]; then printf '%s\n' "${made[@]}" > "$dir/.basicam-shortcuts"; else : > "$dir/.basicam-shortcuts"; fi

if [ "$write_language" = 1 ]; then  # QSettings("BasiCAM", "BasiCAM CNC"), key view/language
    conf="$config/BasiCAM/$NAME.conf"
    mkdir -p "$config/BasiCAM"
    [ -f "$conf" ] || : > "$conf"
    new="$(awk -v v="$code" '
        /^\[/ { if (inside && !set) { print "language=" v; set = 1 } inside = ($0 == "[view]") }
        inside && /^language=/ { if (!set) print "language=" v; set = 1; next }
        { print }
        END { if (!set) { if (!inside) print "[view]"; print "language=" v } }' "$conf")" && printf '%s\n' "$new" > "$conf"
fi

message="$(say done "$dir/$ID")
$(say remove "$dir/uninstall.sh")"
ldconfig="$(command -v ldconfig || echo /sbin/ldconfig)"
"$ldconfig" -p 2>/dev/null | grep -q 'libxcb-cursor\.so\.0' || message="$message

$(say xcb)"
port_group="$(stat -c %G /dev/ttyS0 2>/dev/null || echo dialout)"
[ "$port_group" != root ] || port_group=dialout
if [ "$(id -u)" != 0 ] && ! id -nG | tr ' ' '\n' | grep -qx "$port_group"; then
    message="$message

$(say serial "$port_group")
    sudo usermod -aG $port_group $(id -un)"
fi
tell info "$message"
exit 0
