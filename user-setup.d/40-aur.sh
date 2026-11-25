#!/bin/bash
set -e

# YAY
if ! command -v yay &> /dev/null
then
    echo "yay not found, installing..."
    cd /opt/yay-git
    makepkg -si --noconfirm
fi

yay_packages=(
    "brave"
    "codelldb-bin"
    "discord"
    "franz"
    "gemini-cli"
    "gnome-disk-utility"
    "google-chrome"
    "grimblast-git"
    "mycli"
    "pgcli"
    "python-dbus-fast"
    "python-pulsectl-asyncio"
    "python-mpegdash"
    "python-tidalapi"
    "satty"
    "sddm-theme-corners-git"
    "slack-desktop-wayland"
    "stylelint"
    "swww"
    "symfony-cli"
    "tidal-hifi-bin"
    "tree-sitter-cli"
    "ttf-fantasque-nerd"
    "ttf-ubuntu-mono-nerd"
    "vivaldi"
    "xsane"
    "yamllint"
    "wlogout"
    "waybar-git"
    "zsh-autosuggestions"
    "zsh-syntax-highlighting"
)
yay -Sy --noconfirm "${yay_packages[@]}"
