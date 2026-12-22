# Mother station

*[English version](README.md)*

Faites revivre votre **Mother Sen.se** et ses **Motion Cookies**, chez vous, sans le cloud Sen.se
qui a fermé.

Mother station est un petit serveur pour Raspberry Pi (ou tout ordinateur avec Python 3.9 ou plus).
La Mother s'y connecte à la place de `in.sen.se`, et vous retrouvez un tableau de bord sur votre réseau.

- Une carte par Cookie, en direct : température d'une pièce, frigo, porte, médicaments, plantes,
  café, activité, alarme intrusion, présence, objet surveillé
- Courbes d'historique (24 h, 7 jours, 30 jours)
- L'allure de la Mother : couleur des yeux, bouche colorée ou éteinte, mode nuit, volume
- Sons et réveils, avec jours de répétition
- Alertes (frigo ouvert ou trop chaud, pile faible, Cookie muet, médicament, plantes, intrusion…) envoyées sur les yeux de la Mother, le tableau de bord, le navigateur ou le téléphone (ntfy)
- Installation d'une Mother neuve ou réinitialisée, par le port Ethernet du Pi
- Interface en français et en anglais, protégée par mot de passe
- Sauvegarde de la configuration (fichier), liaison avec mother-hub et sauvegarde automatique chiffrée
  de bout en bout (module facultatif `cryptography`)
- Aucune dépendance obligatoire en dehors de la bibliothèque standard de Python

> Mother station est un projet indépendant, sans lien avec Sen.se.
> « Mother » et « Sen.se » sont des marques de leurs propriétaires.

## Essai rapide (sur n'importe quel ordinateur)

Guide complet, avec les prérequis pour Raspberry Pi, Linux, macOS et Windows : [INSTALL.fr.md](INSTALL.fr.md).

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
python3 -m mother_station passwd                  # mot de passe de l'interface
python3 -m mother_station serve --port 8080       # puis ouvrez http://localhost:8080/
```

Pas de Mother sous la main ? Lancez une Mother simulée avec quatre Cookies, dans un autre terminal :

```bash
python3 -m mother_station simulate --port 8080 --speed 10
```

Une vraie Mother appelle le port 80 : lancez alors la station sans `--port` (port 80 par défaut, `sudo`
si le système l'exige), ou installez-la sur un Raspberry Pi. Le port se règle aussi dans `config.toml`
(`port = 8080`) : voir [INSTALL.fr.md](INSTALL.fr.md).

## Raspberry Pi

Cible testée : Raspberry Pi OS Bookworm, Pi relié à la box en Wi-Fi (`wlan0`), son port Ethernet
(`eth0`) libre pour installer les Mother.

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
sudo bash deploy/install.sh --address 192.168.0.10
```

`--address` est l'adresse du Pi sur votre réseau : réservez-la dans votre box. L'installation crée le
service `mother-station`, le fichier de réglages `/etc/mother-station/config.toml`, et demande le mot
de passe de l'interface.

Options : `--import DOSSIER` (données du prototype de 2026), `--library DOSSIER` (votre bibliothèque
de sons, voir [docs/library.md](docs/library.md) pour télécharger celle d'origine), `--setup-if none` (pas de port d'installation),
`--lan-if`, `--port`. Désinstallation : `sudo bash deploy/uninstall.sh` (avec `--purge` pour effacer
les données).

### Passer une Mother sur la station

- **Une Mother qui utilise déjà un autre serveur** garde l'adresse qu'elle a mémorisée. Donnez cette
  adresse à la station (même IP réservée pour le Pi), ou faites d'abord envoyer la nouvelle par l'ancien serveur.
- **Une Mother neuve ou réinitialisée** : branchez-la sur le port Ethernet du Pi et ouvrez `/setup`.
  La station répond à sa recherche de `in.sen.se`, lui donne son adresse sur votre réseau, et elle
  peut ensuite aller sur votre box.

## Réglages

`config.toml` (ou variables d'environnement `MOTHER_STATION_<NOM>`) : voir le tableau du
[README anglais](README.md#settings).

## Développement

```bash
python3 -m unittest discover -s tests -v
```

## Sécurité

- L'interface demande un mot de passe. Gardez la station sur votre réseau local : **n'ouvrez pas de
  port sur votre box**. Pour un accès à distance, passez par un VPN comme Tailscale ou WireGuard.
- La Mother parle en WebSocket non chiffré et ne peut pas authentifier le serveur : c'est une limite
  du matériel.

## Remerciements

Le protocole a été compris à partir de nos propres captures réseau, avec l'aide des travaux publiés
par la communauté du [forum Nabaztag](https://nabaztag.forumactif.fr/t15361-free-mother) (notamment le
projet [freemother](https://github.com/ccarlo64/freemother) de carlo64, en 2018).
Mother station ne réutilise pas le code de ce projet.

## Licence

[MIT](LICENSE). Icônes : [Lucide](https://lucide.dev) (ISC), voir [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
