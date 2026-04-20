# 🍽️ Ghost Resto Hunter — Guide d'installation pas à pas

## Pour Windows · Niveau débutant · Temps estimé : 20 minutes

---

## ÉTAPE 1 · Installer Python (5 min)

Python est le "moteur" qui fait tourner le système. Tu ne l'as probablement pas encore.

### 1.1 — Télécharger Python

Ouvre ton navigateur et va sur :

👉 **https://www.python.org/downloads/**

Clique sur le gros bouton jaune **"Download Python 3.12.x"** (ou la version affichée).

### 1.2 — Installer Python

Quand le fichier est téléchargé, **double-clique dessus** pour lancer l'installation.

⚠️ **TRÈS IMPORTANT** — Sur le premier écran de l'installeur :

- [x] Coche la case **"Add python.exe to PATH"** (en bas de la fenêtre)
- Puis clique sur **"Install Now"**

> Si tu oublies de cocher cette case, rien ne marchera dans le terminal.
> En cas de doute, désinstalle Python et recommence en cochant la case.

Attends que l'installation finisse, puis clique "Close".

### 1.3 — Vérifier que ça marche

Ouvre le **Terminal Windows** :
- Appuie sur la touche **Windows** de ton clavier
- Tape **"cmd"**
- Clique sur **"Invite de commandes"**

Dans la fenêtre noire qui s'ouvre, tape exactement ceci et appuie sur Entrée :

```
python --version
```

Tu dois voir quelque chose comme : `Python 3.12.7`

Si tu vois un message d'erreur, c'est que la case "Add to PATH" n'était pas cochée.
Désinstalle Python (Paramètres > Applications) et recommence l'étape 1.2.

---

## ÉTAPE 2 · Télécharger le projet (2 min)

### 2.1 — Récupérer le fichier ZIP

Tu as déjà reçu le fichier **ghost_resto_hunter.zip** dans notre conversation Claude.
Clique dessus pour le télécharger. Il va dans ton dossier **Téléchargements**.

### 2.2 — Décompresser le projet

- Va dans ton dossier **Téléchargements**
- Fais un **clic droit** sur `ghost_resto_hunter.zip`
- Clique sur **"Extraire tout..."**
- Choisis un emplacement simple, par exemple : `C:\Users\TonNom\Documents\`
- Clique **"Extraire"**

Tu obtiens un dossier `restaurant_prospector` dans Documents.

---

## ÉTAPE 3 · Installer les dépendances (3 min)

### 3.1 — Ouvrir le terminal dans le bon dossier

- Ouvre l'**Explorateur de fichiers**
- Navigue jusqu'au dossier `restaurant_prospector`
- Clique dans la **barre d'adresse** en haut (là où il y a le chemin du dossier)
- Tape **"cmd"** et appuie sur **Entrée**

> Ça ouvre un terminal directement dans le bon dossier. C'est la méthode la plus simple !

### 3.2 — Installer les librairies Python

Dans le terminal, copie-colle cette commande et appuie sur Entrée :

```
pip install requests playwright python-dotenv
```

Attends que tout s'installe (ça télécharge des fichiers, c'est normal).

### 3.3 — Installer le navigateur pour le scraping

Toujours dans le terminal :

```
playwright install chromium
```

> Cette commande installe un navigateur web invisible que le programme utilisera
> pour aller sur Google Maps automatiquement.

---

## ÉTAPE 4 · Configurer tes clés API (5 min)

C'est l'étape la plus importante. Tu vas dire au système comment se connecter à tes services.

### 4.1 — Créer le fichier .env

Dans le dossier `restaurant_prospector`, tu vois un fichier `.env.example`.

- Fais un **clic droit** dessus → **Copier**
- Fais un **clic droit** dans le dossier → **Coller**
- **Renomme** la copie en `.env` (enlève le `.example` à la fin)

> Windows peut te demander "Voulez-vous modifier l'extension ?". Dis **Oui**.
> Si tu ne vois pas les extensions, va dans Affichage > cocher "Extensions de noms de fichiers".

### 4.2 — Remplir tes clés

Fais un **clic droit** sur `.env` → **Ouvrir avec** → **Bloc-notes**

Remplace les valeurs comme ceci :

```
# ── API Emergent.sh ──
EMERGENT_API_KEY=ta_vraie_cle_emergent_ici
EMERGENT_API_BASE=https://api.emergent.sh/v1

# ── OpenAI (pour lire les photos de menus) ──
OPENAI_API_KEY=sk-ta_vraie_cle_openai_ici

# ── Google Places API (optionnel mais recommandé) ──
GOOGLE_PLACES_API_KEY=

# ── Gmail pour envoyer les emails ──
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=ton.email@gmail.com
SMTP_PASSWORD=ton_mot_de_passe_application
SENDER_NAME=Ton Prénom Nom
SENDER_EMAIL=ton.email@gmail.com
```

**Sauvegarde** le fichier (Ctrl+S) et ferme le Bloc-notes.

### 4.3 — Où trouver chaque clé ?

**Clé Emergent.sh :**
- Connecte-toi sur ton dashboard Emergent.sh
- Va dans Settings ou API Keys
- Copie ta clé

**Clé OpenAI :**
- Va sur https://platform.openai.com/api-keys
- Clique "Create new secret key"
- Copie-la immédiatement (elle ne sera plus visible après)

**Mot de passe Gmail (important !) :**

⚠️ Tu ne peux PAS utiliser ton mot de passe Gmail normal. Google bloque ça.
Tu dois créer un **"Mot de passe d'application"** :

1. Va sur https://myaccount.google.com/security
2. Active la **Validation en deux étapes** si ce n'est pas déjà fait
3. Ensuite va sur https://myaccount.google.com/apppasswords
4. Nom de l'application : tape **"Ghost Resto"**
5. Clique **"Créer"**
6. Google te donne un code de 16 lettres (ex: `abcd efgh ijkl mnop`)
7. Copie ce code SANS les espaces dans ton `.env` à la ligne `SMTP_PASSWORD`

---

## ÉTAPE 5 · Premier test en mode démo (2 min)

Avant de lancer sur de vraies données, on vérifie que tout marche.

### 5.1 — Lancer le mode démo

Dans ton terminal (toujours dans le dossier `restaurant_prospector`), tape :

```
python master.py --demo
```

### 5.2 — Ce que tu dois voir

Le système va dérouler les 5 modules en ~10 secondes :

```
MODULE 1 — Sourcing SIRENE       ✅ 12 leads
MODULE 2 — Diagnostic Web        ✅ 8 leads GOLD
MODULE 3 — Template Routing      ✅ 5 Brasserie, 3 Monde, 1 Street-Food
MODULE 4 — Génération Emergent   ✅ 8 maquettes (simulées)
MODULE 5 — Sales Outreach        ✅ 8 emails (dry run)
```

### 5.3 — Vérifier les résultats

Ouvre le dossier `output/` dans ton explorateur de fichiers :

- **leads_final.csv** → Ouvre avec Excel. Tu verras tous les leads avec leurs notes, templates, et URLs de maquette.
- **email_preview_xxxxx.html** → Double-clique pour ouvrir dans ton navigateur. C'est l'aperçu de l'email que le gérant recevra.

Si tout ça marche : bravo, le système est opérationnel ! 🎉

---

## ÉTAPE 6 · Lancer en production (le vrai jus)

### 6.1 — Module 1 seul : Trouver les restaurants

```
python master.py --only 1
```

> Ce module interroge la base SIRENE de l'État français (gratuit, légal).
> Il va trouver tous les restaurants de Paris avec plus de 5 salariés.
> Résultat : un fichier data/leads_sirene.csv

### 6.2 — Module 2 : Scanner Google Maps

```
python master.py --only 2
```

> Le programme va ouvrir un navigateur invisible et chercher chaque restaurant
> sur Google Maps. Il vérifie la note, le nombre d'avis, et surtout : est-ce
> qu'ils ont un site web ? Ceux qui n'en ont pas ET qui ont une note > 4.2
> sont marqués "GOLD".
>
> ⏱️ C'est la partie la plus longue : ~10 secondes par restaurant.
> Pour 200 restaurants, compte ~30 minutes.

### 6.3 — Modules 3, 4, 5 : Router, Générer, Envoyer

```
python master.py --from-module 3
```

> Ceci lance les modules 3, 4 et 5 d'affilée.
> Le module 5 est en mode "dry run" par défaut (pas d'envoi réel d'email).

### 6.4 — Envoyer les emails pour de vrai

Quand tu es satisfait des aperçus dans le dossier `output/` :

```
python master.py --only 5 --live
```

> ⚠️ Cette commande ENVOIE réellement les emails.
> Vérifie bien les aperçus HTML avant !

---

## 🔧 En cas de problème

### "python n'est pas reconnu"
→ Python n'est pas dans le PATH. Désinstalle et réinstalle en cochant la case "Add to PATH".

### "'pip' n'est pas reconnu"
→ Essaie `python -m pip install requests playwright` à la place.

### "ModuleNotFoundError: No module named 'requests'"
→ Lance `pip install requests` dans le terminal.

### Le Module 2 est très lent ou bloqué
→ Google détecte parfois le scraping. Deux solutions :
  1. Utilise plutôt l'API Google Places (ajoute ta clé dans .env) :
     `python master.py --only 2 --maps-mode places_api`
  2. Ou patiente — les délais aléatoires sont là pour éviter le blocage.

### "SMTP Authentication Error"
→ Vérifie que tu utilises bien un Mot de passe d'application (étape 4.3).
  Le mot de passe Gmail normal ne marche pas.

### J'ai modifié le .env mais rien ne change
→ Le fichier .env n'est pas lu automatiquement. Ajoute cette commande avant
  de lancer master.py, ou installe python-dotenv :
  `pip install python-dotenv`
  Puis ajoute ces 2 lignes au tout début de master.py :
  ```
  from dotenv import load_dotenv
  load_dotenv()
  ```

---

## 📋 Récapitulatif des commandes

| Commande | Ce qu'elle fait |
|----------|-----------------|
| `python master.py --demo` | Test complet avec données fictives |
| `python master.py` | Pipeline complet en production (emails non envoyés) |
| `python master.py --live` | Pipeline complet AVEC envoi d'emails |
| `python master.py --only 1` | Sourcing SIRENE uniquement |
| `python master.py --only 2` | Scan Google Maps uniquement |
| `python master.py --from-module 3` | Reprend à partir du module 3 |
| `python master.py --only 5 --live` | Envoie les emails (après vérification) |

---

## 🎯 Stratégie recommandée pour démarrer

1. **Jour 1** — Lance le mode `--demo` pour vérifier que tout tourne
2. **Jour 1** — Lance le Module 1 seul pour avoir tes vrais leads SIRENE
3. **Jour 2** — Lance le Module 2 sur les 20 premiers leads (modifie le CSV pour ne garder que 20 lignes)
4. **Jour 2** — Regarde les leads GOLD dans Excel et vérifie qu'ils sont pertinents
5. **Jour 3** — Lance les Modules 3-4 pour générer les premières maquettes sur Emergent.sh
6. **Jour 3** — Ouvre les previews dans ton navigateur et valide le rendu
7. **Jour 4** — Envoie les 5 premiers emails manuellement (copie le HTML depuis les previews)
8. **Jour 5** — Si les retours sont bons, lance le Module 5 en `--live`

> Commence petit, valide, puis monte en puissance. Ne lance pas tout d'un coup
> sur 500 restaurants le premier jour !
