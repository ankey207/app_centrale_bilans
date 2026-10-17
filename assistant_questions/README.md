# Assistant de questions — Centrale des bilans

Outil séparé de l'application de production : il répond aux questions en langage naturel sur les
états financiers de la Centrale des bilans, en s'appuyant sur la couche sémantique
[SLayer](https://github.com/MotleyAI/slayer) et sur le modèle de langage DeepSeek.

## Principe de confidentialité

Le modèle de langage **ne voit jamais les données**.

1. Il consulte uniquement la couche sémantique SLayer : description des modèles et des colonnes,
   règles de calcul, mémoires métier et valeurs de **nomenclature** (codes et libellés d'activités,
   types de contrôle, pays, catégories d'effectifs…). Aucun nom d'entreprise, aucune ville, aucun montant.
2. Il propose une requête SLayer et un résumé en français de ce qu'elle calcule.
3. SLayer valide la requête « à blanc » (compilation en SQL, sans exécution).
4. L'application exécute la requête et affiche directement le tableau. Le résultat ne repart jamais
   vers le modèle et n'entre pas dans son historique de conversation.

## Contenu

| Fichier | Rôle |
|---|---|
| `configurer_slayer.py` | Construit la base de connaissances SLayer : source de données, modèles et jointures, colonnes calculées et mesures (règles de calcul), mémoires métier et requêtes types. |
| `referentiel.py` | Libellés officiels des postes de la liasse, codes des notes, formes juridiques, catégories d'effectifs, zones de pays, et liste des colonnes de nomenclature autorisées. |
| `agent.py` | Dialogue avec DeepSeek, outils sans données, validation et exécution des requêtes. |
| `app.py` | Interface Streamlit. |
| `controle_donnees.py` | Contrôle local des charges extrêmes et avertissement ; les montants restent dans les calculs et ne sont pas transmis au modèle. |
| `config.py` | Paramètres lus dans `.env`. |
| `slayer_data/slayer.db` | Stockage de SLayer (généré, exclu de git). |

La base DuckDB de l'application (`database/centrale_bilans_<exercice>.duckdb`) est ouverte
**en lecture seule** et n'est jamais modifiée.

## Installation (une fois)

Depuis ce dossier, avec [uv](https://docs.astral.sh/uv/) :

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
copy .env.example .env
```

Renseigner ensuite `DEEPSEEK_API_KEY` dans `.env`.

## Construire la base de connaissances

```powershell
.venv\Scripts\python.exe configurer_slayer.py
```

À relancer après chaque migration de la base ou modification des règles (environ 1 minute).
Le stockage SLayer est alors recréé entièrement : les règles et mémoires de référence sont celles
définies dans `configurer_slayer.py`.

## Lancer l'assistant

```powershell
.venv\Scripts\streamlit run app.py --server.port 8510 --server.address localhost
```

Puis ouvrir http://localhost:8510. L'option `--server.address localhost` réserve l'accès à ce poste ;
sans elle, Streamlit est joignable depuis le réseau, ce qui exposerait les tableaux.

Fermer l'assistant avant de relancer la migration de la base : il garde la base ouverte en lecture
et Windows empêcherait son remplacement.

## Ce que l'assistant sait faire

- Compter et ventiler les entreprises (système comptable, type de contrôle, forme juridique,
  activité, groupe, division, ville…).
- Agréger les indicateurs financiers calculés selon les conventions de l'application : chiffre
  d'affaires, valeur ajoutée, EBE, résultat net, bilan, fonds de roulement, BFR, trésorerie, TFT,
  effectifs (YO), masse salariale, pays de contrôle du capital.
- Calculer les ratios disponibles dans la couche sémantique entreprise par entreprise et leurs statistiques
  (médiane, moyenne…), ou des ratios sur totaux.
- Détailler n'importe quel poste de la liasse, les effectifs par catégorie, l'actionnariat,
  les charges par compte et les notes 28 et 3C.
- Expliquer les définitions et règles de calcul, sans requête.

## Règles de calcul et disponibilité

- **Déclarations prioritaires** : conserver YE, YL, YO, TOT_SAL et les totaux
  du bilan déclarés, même si leurs détails sont incohérents. La centrale ne
  réaffecte plus ces écarts aux permanents YF/YM. Les règles RN, les conversions
  et les fusions du bilan sont partagées dans `APP/declarations_comptables.py`.
- **Permanents nationaux et non nationaux** : YF pour les salariés internes ;
  nationaux = hommes + femmes nationaux ; non nationaux = les quatre colonnes
  UEMOA et hors UEMOA. YM concerne le personnel extérieur permanent.
- **Répartition du CA** : pour reproduire `RepartitionCa`, filtrer `chiffre_affaires >= 0`.
  Un total de CA sans ce filtre inclut les montants négatifs déclarés.

- **RN** : utiliser exclusivement la table `resultat`. NORMAL utilise XI ; SMT utilise
  **KZC directement, sans reconstitution ni condition sur KX**. Un zéro déclaré reste valide.
  Sans valeur exploitable dans `resultat`, le RN reste NULL, même si HB existe au passif.
- **CA** : somme des valeurs disponibles de `XB + KA + KB`, même lorsqu'une SMT comporte
  une ligne XB. Si les trois valeurs sont absentes ou inexploitables, le CA est NULL.
- **Indépendance financière** : `100 × (CP + HA + HB) / (DF + HA + HB + HC)`.
- **Endettement global** : `100 × (DD + DP + HC + HD) / (DZ + HZ)`.
- **TFT et CAF** : NORMAL uniquement. Une ligne TFT parasite ne rend pas ces indicateurs
  disponibles pour une SMT. La convention CAF / immobilisations nettes reste `100 × FA / (AZ + GA)`.
- **Productivité** : NORMAL uniquement, avec XC observé et YO strictement positif.
  `productivite_par_employe = XC / YO`, en **FCFA par personne** ; diviser par 1 000 000
  pour les millions FCFA utilisés dans la maquette. Les agrégats VA/EBE généraux conservent
  les formules combinées de la maquette ; leur population est distincte de celle de la productivité.
- **Données absentes** : NULL représente une valeur indisponible, pas un zéro. La présence
  d'un état ne garantit pas celle d'un indicateur. Les zéros observés restent valides. Les
  statistiques ignorent les NULL ; sans valeur exploitable, le résultat correspond à N/A.
  Compter les valeurs disponibles avec `count(indicateur)`, plutôt qu'avec la présence de l'état.
- **Ratios sur totaux** : les mesures `marge_nette_globale`, `taux_valeur_ajoutee_global`
  et `productivite_globale` imposent la même population au numérateur et au dénominateur.
  La productivité globale retient les seules entreprises NORMAL ayant XC observé et YO positif.
- **Statistiques de la maquette** : moyenne, minimum, quartiles continus, médiane, maximum
  et écart-type de population (`stddev_pop`). L'écart-type d'échantillon (`stddev_samp`)
  est une autre notion, à utiliser seulement sur demande explicite.
- **Classements d'entreprises** : grouper par identifiant et nom pour préserver les homonymes.
  Les alias des mesures doivent être distincts des noms des colonnes du modèle.

La conversion numérique accepte les virgules décimales, les espaces ordinaires et les
espaces insécables, y compris les espaces fines insécables. Les valeurs non finies (`NaN`,
`Infinity` ou dépassement numérique) sont inexploitables et deviennent NULL. Les très
grands montants finis restent conservés, conformément à la décision métier.
Les variantes de code `S.M.T` sont publiées sous le code canonique `SMT` dans les filtres.
Une somme de dénominateur nulle, même par annulation de valeurs positives et négatives,
donne un ratio global indisponible (NULL), sans résultat infini.

## Avertissement sur les charges source

Le contrôle local signale les charges dont le montant absolu dépasse `10¹⁸ FCFA`.
Ce seuil sert uniquement à attirer l'attention sur des données à vérifier ; il n'est
pas une norme comptable ou BCEAO et ne déclenche aucune exclusion.

Conformément à la décision métier, **les montants signalés restent intégralement dans les
calculs**. L'interface affiche un avertissement avec le nombre de valeurs concernées,
leur montant maximal en valeur absolue et les postes correspondants. Ce contrôle ouvre
la base en lecture seule, se rafraîchit après son remplacement ou sa modification et
n'alimente ni les outils du modèle de langage ni son historique.

Le contrôle de cohérence partagé signale aussi les contradictions des effectifs,
salaires et bilans. La comparaison entre HB et le RN reconstitué a été retirée
après la décision de calculer le RN uniquement depuis `resultat`. Ces
avertissements restent locaux et ne déclenchent aucune correction des montants.

## Concordance avec la centrale

Le diagnostic initial est conservé dans
[`diagnostics/rapport_divergences.md`](diagnostics/rapport_divergences.md).
Le bilan après correction est dans
[`diagnostics/rapport_corrections.md`](diagnostics/rapport_corrections.md).
La règle actuelle utilise directement XI pour NORMAL et KZC pour SMT, depuis
`resultat` uniquement : voir le [rapport RN KZC](diagnostics/rapport_rn_kzc.md).
Pour relancer les comparaisons après correction, sans modifier les maquettes :

```powershell
.\assistant_questions\.venv\Scripts\python.exe -X utf8 -B assistant_questions\diagnostics\comparer_synthese.py --kzc
```

Les résultats actuels sont écrits dans `diagnostics/rn_kzc/` ; les étapes
précédentes restent dans `diagnostics/rn_resultat_seul/` et
`diagnostics/apres_corrections/`. Ce contrôle
exécute les vraies fonctions de production et les requêtes SLayer sur la même
base, avec les environnements propres aux deux applications, sans appel à DeepSeek.

## Tests

Depuis la racine du projet, avec l'environnement propre à l'assistant :

```powershell
.\assistant_questions\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s assistant_questions\tests -v
```

Les tests utilisent des liasses synthétiques et de vrais moteurs DuckDB et SLayer dans
des dossiers temporaires. Ils vérifient les règles NORMAL/SMT, les valeurs absentes et
les zéros, les ratios sur population commune, les statistiques, les homonymes et la
compilation des requêtes types. Les tests Streamlit contrôlent l'avertissement et son
absence de transmission à l'historique du modèle. Aucun appel à DeepSeek n'est nécessaire.

Après une modification des règles, reconstruire la base de connaissances puis redémarrer
l'assistant pour utiliser les définitions actualisées.
