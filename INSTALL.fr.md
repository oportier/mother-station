# Installer Mother station

*[English version](INSTALL.md)*

Ce guide décrit l'installation sur **Raspberry Pi** (recommandé), **Linux**, **macOS** et **Windows**.
Vous y trouverez aussi le passage de votre Mother sur la station et les problèmes les plus courants.

## 1. Avant de commencer

### Ce qu'il vous faut

| | |
|---|---|
| **Une Mother Sen.se** | et ses Motion Cookies |
| **Un ordinateur allumé en permanence** | la Mother se connecte à la station en continu : si l'ordinateur s'éteint ou se met en veille, elle perd sa station. Un Raspberry Pi est idéal (peu de courant, silencieux). |
| **Python 3.9 ou plus récent** | rien d'autre : Mother station n'utilise que la bibliothèque standard de Python |
| *Facultatif :* le module **cryptography** | seulement pour les sauvegardes automatiques chiffrées vers mother-hub (`sudo apt install python3-cryptography` sur Raspberry Pi OS, `python3 -m pip install cryptography` ailleurs) ; installé par `deploy/install.sh` |
| **Le même réseau local** | l'ordinateur et la Mother doivent être sur la même box (Wi-Fi ou câble pour l'ordinateur, câble Ethernet pour la Mother) |
| **Une adresse IP fixe** pour l'ordinateur | réservez-la dans votre box (« bail DHCP statique » ou « réservation d'adresse »). La Mother mémorise l'adresse de son serveur : si elle change, la Mother ne retrouve plus la station. |
| **Le port 80 libre** | la Mother appelle toujours le port 80 de son serveur |
| **Un navigateur** | pour le tableau de bord, sur l'ordinateur, une tablette ou un téléphone du même réseau |

### Quelle machine choisir ?

| Machine | Pour quoi | Remarques |
|---|---|---|
| **Raspberry Pi** (3, 4, 5 ou Zero 2 W) | **l'usage au quotidien** | installation automatique (service qui démarre seul), port Ethernet pour installer une Mother neuve ou réinitialisée |
| **Linux** (Debian, Ubuntu…) | un serveur ou un mini-PC déjà allumé | même installateur que le Pi, sans le port d'installation |
| **macOS** | essayer, développer | l'ordinateur ne doit pas se mettre en veille |
| **Windows** | essayer | pas encore testé par le projet : vos retours sont bienvenus |

### Récupérer Mother station

Avec git :

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
```

Sans git, téléchargez l'archive ZIP du dépôt (bouton « Code » puis « Download ZIP » sur GitHub),
décompressez-la et ouvrez un terminal dans le dossier `mother-station`.

### Récupérer les sons et animations (conseillé)

Mother station ne contient **aucun son** : les fichiers d'origine appartiennent à leurs auteurs. Une
Mother qui a gardé les siens n'en a pas besoin ; une Mother **neuve ou réinitialisée** reste muette
sans eux, et le tableau de bord ne peut pas les jouer. Ils sont publiés par le projet
[freemother](https://github.com/ccarlo64/freemother) ; téléchargez-les vous-même, sous votre
responsabilité, dans le dossier `mother-station` :

```bash
curl -L -o sound_e_animation.zip https://raw.githubusercontent.com/ccarlo64/freemother/d5ffdec4078525f90d4be4db868c2b4c1b7a1f9e/ver_11/sound_e_animation.zip
unzip sound_e_animation.zip
```

Le dossier `sound_e_animation` ainsi créé n'est jamais envoyé sur git. Vérification de l'archive et
détails : [docs/library.md](docs/library.md).

## 2. Raspberry Pi (recommandé)

Cible testée : **Raspberry Pi OS Bookworm** (Lite suffit), Pi relié à la box en **Wi-Fi** (`wlan0`).
Son port **Ethernet** (`eth0`) reste libre pour installer les Mother neuves.

### 2.1 Préparer le Pi

1. Avec **Raspberry Pi Imager**, écrivez Raspberry Pi OS Lite sur la carte micro-SD. Dans les réglages
   de l'Imager, choisissez un nom (par exemple `mother`), un utilisateur et son mot de passe, votre
   Wi-Fi, et activez **SSH**.
2. Démarrez le Pi, puis repérez son adresse dans la liste des appareils de votre box.
3. **Réservez cette adresse** pour le Pi dans la box (par exemple `192.168.0.10`).
4. Connectez-vous au Pi depuis votre ordinateur :

   ```bash
   ssh utilisateur@mother.local      # ou ssh utilisateur@192.168.0.10
   sudo apt update && sudo apt install -y git
   ```

### 2.2 Installer

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
curl -L -o sound_e_animation.zip https://raw.githubusercontent.com/ccarlo64/freemother/d5ffdec4078525f90d4be4db868c2b4c1b7a1f9e/ver_11/sound_e_animation.zip
unzip sound_e_animation.zip
sudo bash deploy/install.sh --address 192.168.0.10 --library sound_e_animation
```

L'installateur :

- installe Python, `dnsmasq` et `nftables` si besoin ;
- copie le programme dans `/opt/mother-station` et les données dans `/var/lib/mother-station` ;
- écrit les réglages dans `/etc/mother-station/config.toml` ;
- copie les sons et animations (`--library`) dans `/var/lib/mother-station/library` ;
- prépare le **port d'installation** sur `eth0` (réseau `192.168.50.x`), pour les Mother neuves ;
- crée et démarre le service `mother-station`, qui redémarre tout seul avec le Pi ;
- vous demande le **mot de passe** de l'interface.

Options utiles :

| Option | Rôle |
|---|---|
| `--address IP` | adresse du Pi sur votre réseau (obligatoire) |
| `--lan-if IF` | interface reliée à la box (par défaut `wlan0` ; `eth0` si le Pi est en câble) |
| `--setup-if IF` | port d'installation des Mother (par défaut `eth0`) ; `none` pour s'en passer, obligatoire si le Pi est relié à la box par `eth0` |
| `--library DOSSIER` | votre bibliothèque de sons et d'animations (voir [docs/library.md](docs/library.md), qui donne la commande pour télécharger celle d'origine) |
| `--data DOSSIER` | reprendre les données d'une autre station (voir « Déménager une station ») |
| `--rfxcom PORT` | récepteur radio 433 MHz RFXCOM : `auto` ou son port (voir « Sondes radio ») |
| `--import DOSSIER` | reprendre les données du prototype de 2026 (`mother.db`, `applications.json`) |
| `--port N` | port des Mother, en HTTP (par défaut 80 ; un autre port se donne à la Mother avec mother-rebirth : `--to ADRESSE:PORT`) |
| `--https-port N` | interface web en https sur ce port, par exemple 443 (voir « Interface en https ») |

### 2.3 Au quotidien

```bash
sudo systemctl status mother-station          # état du service
sudo journalctl -u mother-station -f          # journal en direct
sudo systemctl restart mother-station         # après une modification de config.toml
```

**Mettre à jour** : `cd mother-station && git pull && sudo bash deploy/install.sh --address 192.168.0.10`.
Vos réglages (`config.toml`), vos données et votre bibliothèque de sons sont conservés : inutile de
redonner `--library` ou `--data`.

**Sauvegarder** : copiez le dossier `/var/lib/mother-station` (base de données et mot de passe).

**Désinstaller** : `sudo bash deploy/uninstall.sh` (ajoutez `--purge` pour effacer aussi les données).

## 3. Linux (Debian, Ubuntu et dérivés)

L'installateur du Pi fonctionne sur toute distribution qui utilise `apt` et `systemd`. Sans port
d'installation, NetworkManager n'est pas nécessaire :

```bash
ip -br addr                                   # repérez l'interface reliée à la box (eth0, enp3s0, wlan0…)
sudo bash deploy/install.sh --address 192.168.0.10 --lan-if enp3s0 --setup-if none --library sound_e_animation
```

Points testés sur un mini PC Ubuntu et un Intel Compute Stick sous Debian 13 :

- **Pas de serveur SSH** après une installation de bureau : `sudo apt install -y openssh-server`, puis
  connectez-vous depuis votre ordinateur (`ssh utilisateur@adresse`), où le copier-coller fonctionne.
- **Machine en Wi-Fi seulement** : donnez son interface Wi-Fi (`--lan-if wlp2s0`, nom donné par
  `ip -br addr`) et coupez l'économie d'énergie du Wi-Fi, qui rend la connexion de la Mother instable.
  Avec NetworkManager : `nmcli connection modify "NOM_DU_RESEAU" 802-11-wireless.powersave 2`.
- **Un dépôt tiers en erreur** (`apt-get update` qui échoue sur un PPA) n'arrête plus l'installation :
  elle continue avec un avertissement.

Sur une autre distribution (Fedora, Arch…), lancez la station à la main (voir la section macOS, les
commandes sont les mêmes), ou adaptez le fichier `deploy/mother-station.service` : il donne le droit
d'utiliser le port 80 sans être administrateur (`CAP_NET_BIND_SERVICE`).

Si un pare-feu est actif, ouvrez le port 80 **pour votre réseau local seulement**, par exemple
`sudo ufw allow from 192.168.0.0/24 to any port 80 proto tcp`.

### Déménager une station (d'un Mac vers un Pi ou un mini PC)

1. Le plus simple : donnez à la nouvelle machine **la même adresse** que l'ancienne, réservée dans la
   box ; la Mother n'a rien à réapprendre. Sinon, sur l'ancienne machine, relancez la station avec la
   **nouvelle adresse** pour que la Mother la mémorise (`MOTHER_STATION_PUBLIC_ADDRESS=192.168.0.20`),
   attendez qu'elle se reconnecte, puis **arrêtez la station** (Ctrl+C) et ne la relancez plus.
2. Préparez le paquet (programme, données, bibliothèque de sons) :
   `bash deploy/pack.sh --data ./data --library ./sound_e_animation` (les messages personnels de
   `data/sounds` sont emportés avec les données)
3. Copiez `mother-station-pack.tgz` sur la nouvelle machine, puis :
   ```bash
   tar -xzf mother-station-pack.tgz && cd mother-station
   sudo bash deploy/install.sh --address 192.168.0.20 --lan-if enp3s0 --setup-if none \
     --data pack/data --library pack/library
   ```
4. Branchez la Mother sur la box : elle appelle directement la nouvelle adresse. Le mot de passe de
   l'interface web, les Cookies, les Apps et l'historique sont repris.

### Sondes radio 433 MHz (récepteur RFXCOM)

Un récepteur RFXCOM RFXtrx433E branché en USB sur la station lui fait recevoir les sondes Oregon (température, humidité, pression) et les émetteurs OWL (consommation électrique). Sur Linux, à l'installation ou à une mise à jour :

```bash
sudo bash deploy/install.sh --address 192.168.0.10 … --rfxcom auto
```

`auto` trouve le récepteur tout seul ; vous pouvez aussi donner son port (`/dev/ttyUSB0`). L'installateur donne au service l'accès aux seuls ports série USB. Sur un Mac, ajoutez dans `config.toml` la ligne `rfxcom_port = "/dev/cu.usbserial-…"` (le nom donné par `ls /dev/cu.usbserial-*`), puis relancez la station.

Ensuite : **Mes objets › Rechercher un Cookie**. Les sondes à portée y apparaissent avec leurs mesures ; « Ajouter » en fait un objet, auquel vous donnez une App (Température, Humidité, Baromètre, Électricité). Une sonde Oregon change d'identifiant quand on change ses piles : ajoutez-la de nouveau.

## 4. macOS

### 4.1 Prérequis

1. Ouvrez le **Terminal** et vérifiez Python : `python3 --version` (3.9 ou plus).
   S'il manque, installez-le depuis [python.org](https://www.python.org/downloads/macos/), avec
   [Homebrew](https://brew.sh) (`brew install python`) ou via les outils de développement d'Apple
   (`xcode-select --install`).
2. **Réservez l'adresse du Mac** dans votre box. Pour la connaître : Réglages Système > Réseau.
3. **Empêchez la veille** pendant que la station tourne : Réglages Système > Écran verrouillé (ou
   Économiseur d'énergie), ou lancez la station précédée de `caffeinate -s` (voir plus bas).

### 4.2 Réglages

Créez un fichier `config.toml` dans le dossier `mother-station`. La station le lit au démarrage, et
il n'est pas envoyé sur git :

```toml
# Réglages locaux de Mother station
data_dir = "./data"
# Adresse que les Mother doivent mémoriser (celle du Mac). Vide : la Mother garde la sienne.
public_address = "192.168.0.10"
# Sons et animations, téléchargés comme indiqué en section 1 (voir docs/library.md)
library_dir = "./sound_e_animation"
```

### 4.3 Lancer

```bash
cd mother-station
python3 -m mother_station passwd          # une seule fois : mot de passe de l'interface
python3 -m mother_station serve           # Ctrl+C pour arrêter
```

Ouvrez ensuite `http://localhost/` sur le Mac, ou `http://192.168.0.10/` depuis un autre appareil.

- Depuis macOS 10.14, le port 80 ne demande plus les droits d'administrateur. Si vous voyez
  `Permission denied`, relancez avec `sudo python3 -m mother_station serve`.
- Au premier lancement, macOS peut demander d'**autoriser les connexions entrantes** pour Python :
  acceptez, sinon la Mother ne pourra pas joindre la station.
- Pour que le Mac reste éveillé tant que la station tourne : `caffeinate -s python3 -m mother_station serve`.

## 5. Windows

> Mother station n'a pas encore été testée sous Windows. Elle n'utilise que Python, donc elle devrait
> fonctionner ; signalez-nous tout problème.

### 5.1 Prérequis

1. Installez Python depuis [python.org](https://www.python.org/downloads/windows/) en cochant
   **« Add python.exe to PATH »**. Vérifiez dans PowerShell : `py --version` (3.9 ou plus).
2. **Réservez l'adresse du PC** dans votre box (`ipconfig` affiche l'adresse IPv4 actuelle).
3. Vérifiez que le **port 80 est libre** : `netstat -ano | findstr ":80 "` ne doit rien afficher en
   état `LISTENING`. Sinon, un autre logiciel l'occupe (IIS, Skype, un serveur web…) : arrêtez-le.
4. Réglez l'**alimentation** pour que le PC ne se mette pas en veille (Paramètres > Système >
   Alimentation).

### 5.2 Réglages et lancement

Créez `config.toml` dans le dossier `mother-station`, comme pour macOS (section 4.2), puis dans
PowerShell :

```powershell
cd mother-station
py -m mother_station passwd          # une seule fois : mot de passe de l'interface
py -m mother_station serve           # Ctrl+C pour arrêter
```

Au premier lancement, le **pare-feu Windows** demande d'autoriser Python : cochez **Réseaux
privés** seulement. Ouvrez ensuite `http://localhost/`.

## 6. Premier démarrage

1. Ouvrez le tableau de bord et connectez-vous avec le mot de passe choisi.
2. Pas encore de Mother branchée ? Essayez avec une **Mother simulée** et quatre Cookies, dans un
   second terminal :

   ```bash
   python3 -m mother_station simulate --speed 10
   ```

3. Donnez un surnom à votre Mother et à vos Cookies (Mes objets), puis installez des applications
   sur vos Cookies (page Applications).

### Choisir le port (développement)

Pour développer ou essayer, la station peut écouter sur un autre port que 80. Une vraie Mother appelle
le port 80, sauf si on lui en a donné un autre avec mother-rebirth (`--to ADRESSE:PORT`, vérifié avec
8080) ; le navigateur et la Mother simulée trouvent la station sur n'importe quel port.

```bash
python3 -m mother_station serve --port 8080          # puis http://localhost:8080/
python3 -m mother_station simulate --port 8080 --speed 10   # sans --port : celui de config.toml, sinon 80
```

Le port se règle de trois façons, la première l'emportant sur les suivantes :

| Où | Exemple |
|---|---|
| option de la commande | `serve --port 8080` (et `--host 127.0.0.1` pour n'écouter que sur l'ordinateur) |
| variable d'environnement | `MOTHER_STATION_PORT=8080` (Windows : `$env:MOTHER_STATION_PORT=8080`) |
| `config.toml` | `port = 8080` |

Au démarrage, le journal affiche l'adresse du tableau de bord (`Dashboard: http://localhost:8080/`).
Si le port est déjà pris, la station l'indique et s'arrête. mother-hub, en développement, utilise le
port 8000.

### Interface en https (pour enregistrer des messages au micro)

Les navigateurs n'ouvrent le micro que sur une page en https (ou sur `http://localhost`). La station
peut donc servir son interface en https sur un second port, tandis que les Mother restent en HTTP
simple sur le leur (leur firmware ne connaît pas le chiffrement). Dans `config.toml` :

```toml
port = 80          # les Mother (HTTP)
https_port = 443   # l'interface web (https)
```

Puis `sudo systemctl restart mother-station` (ou `--https-port 443` à l'installation).

- Un navigateur qui ouvre `http://station/` est renvoyé vers `https://station/` ; les Mother ne
  sont pas concernées.
- Sans autre réglage, la station fabrique son propre certificat (dans `data_dir/tls/`) pour son nom,
  `localhost` et ses adresses ; il est refait si l'adresse change. Le navigateur prévient une fois
  (« connexion non privée ») : acceptez-le pour cette adresse. Pour vérifier que c'est bien celui de
  votre station, comparez son empreinte SHA-256 avec celle du journal
  (`https certificate …, SHA-256 fingerprint …`).
- Pour un certificat reconnu sans avertissement (votre propre autorité, ou `tailscale cert` si la
  station est sur Tailscale) : `tls_cert = "/chemin/station.crt"` et `tls_key = "/chemin/station.key"`.
- Il faut `python3-cryptography` (installé par `install.sh`) ou la commande `openssl`.

## 7. Passer votre Mother sur la station

Une Mother mémorise l'adresse de son serveur (`serverUrl`). Deux cas :

- **Votre Mother utilise déjà un serveur local** (un ancien prototype, par exemple) : donnez à la
  station **la même adresse IP**. La Mother se reconnecte toute seule. Si `public_address` est
  renseigné, la station lui confirme ensuite cette adresse.
- **Votre Mother est neuve ou réinitialisée** : elle cherche `in.sen.se`, qui n'existe plus.
  - Sur un **Raspberry Pi** installé avec son port d'installation : branchez la Mother sur le port
    Ethernet du Pi, ouvrez `http://<adresse du Pi>/setup` et suivez les étapes. La station répond à sa
    recherche et lui donne son adresse sur votre réseau. Rebranchez ensuite la Mother sur votre box.
    `public_address` doit être renseigné (l'installateur le fait avec `--address`).
  - Sur **macOS ou Linux sans port d'installation**, utilisez
    [mother-rebirth](https://github.com/oportier/mother-rebirth), un petit programme indépendant :
    branchez la Mother sur un port Ethernet de l'ordinateur (un adaptateur USB-Ethernet convient), puis
    `sudo python3 mother_rebirth.py --to 192.168.0.10 --lang fr` avec l'adresse de votre station. Il lui
    donne cette adresse, vérifie qu'elle l'appelle, puis vous dit de la rebrancher sur la box. Un réglage
    DNS de votre box ne suffit pas : la Mother interroge directement le DNS de Google (8.8.8.8).
  - mother-rebirth sert aussi quand la station **change d'adresse** et que l'ancienne n'est plus
    disponible : il lit sur le câble l'adresse que la Mother appelle et lui donne la nouvelle.

**Ne réinitialisez pas une Mother qui fonctionne.** Une Mother réinitialisée a perdu ses sons et ses
animations : la station les lui renvoie à sa première connexion (une à trois minutes, « Démarrage en
cours » sur le tableau de bord), **à condition d'avoir une bibliothèque** (`library_dir`, section 1) ;
sinon elle reste muette.

## 8. Sauvegarde et mother-hub

Administration › **Sauvegarde** :

- **Télécharger la configuration** : un fichier JSON avec vos réglages (Cookies, Apps et alertes, réveils,
  allure de la Mother). **Restaurer depuis un fichier** remet ces réglages, l'historique est conservé.
- **mother-hub** : son adresse se règle dans `config.toml` (`hub_url = "https://…"`), elle n'est pas
  saisie dans l'interface. Dans mother-hub, « Mes stations › Relier une station » affiche une clé ; collez-la
  ici, vérifiez le compte affiché, puis confirmez. La station contacte mother-hub (https), aucun port
  à ouvrir. « Délier » ou « Révoquer » (depuis mother-hub) coupe la liaison.
- **https obligatoire** vers mother-hub. Le certificat est vérifié avec les autorités du système. En
  développement, mother-hub (Docker) crée son propre certificat dans `mother-hub/docker/certs/hub.crt` :
  indiquez-le à la station dans `config.toml` (`hub_ca_file = "../mother-hub/docker/certs/hub.crt"`), et réglez
  `hub_url = "https://localhost:8443"`. Le http n'est accepté qu'avec `hub_allow_http = true`, sur
  le réseau local.
- **Sauvegarde automatique chiffrée** : choisissez une phrase secrète ; chaque nuit, la station chiffre
  sa configuration et l'envoie à mother-hub, qui ne peut pas la lire. Pour la relire : « Déchiffrer et
  télécharger » dans mother-hub, avec la même phrase, puis « Restaurer depuis un fichier ».

## 9. Problèmes courants

| Symptôme | Piste |
|---|---|
| `Address already in use` | un autre programme occupe le port 80 (ancien serveur, serveur web). Arrêtez-le ou changez `port`. |
| `Permission denied` sur le port 80 | Linux : passez par le service (`install.sh`) ou `sudo`. macOS ancien : `sudo`. |
| `SyntaxError` ou erreur dès le lancement | Python trop ancien : vérifiez `python3 --version` (3.9 ou plus). |
| La Mother ne se connecte pas | même réseau ? adresse IP de la station inchangée ? port 80 ouvert dans le pare-feu ? Regardez la Console (menu Administration) et le journal `data/mother-station.log`. |
| La Mother se déconnecte régulièrement | l'ordinateur se met en veille, ou son adresse IP a changé : réservez-la dans la box. |
| Les Cookies n'apparaissent pas | secouez-les près de la Mother ; un Cookie sans pile ou trop loin reste silencieux. |
| Pas de son dans le navigateur | cliquez une fois dans la page (règle des navigateurs) et vérifiez `library_dir`. |
| Mot de passe oublié | `python3 -m mother_station passwd` ; sur le Pi : `sudo -u mother-station env PYTHONPATH=/opt/mother-station python3 -m mother_station --config /etc/mother-station/config.toml passwd` |

## Sécurité

- Gardez la station **sur votre réseau local** : n'ouvrez pas de port vers Internet sur votre box.
  Pour un accès à distance, utilisez un VPN (Tailscale, WireGuard).
- La Mother communique sans chiffrement et ne peut pas vérifier l'identité du serveur : c'est une
  limite du matériel. Le réseau local doit rester de confiance.
