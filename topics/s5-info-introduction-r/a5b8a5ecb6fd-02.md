---
id: a5b8a5ecb6fd-02
title: "Pivoter, fusionner, facteurs et combinaisons de tableaux"
course: s5-info-introduction-r
source: "S5 Info - Introduction à R/Généralités/Resume 3 -Data manipulation.pdf"
pages: [2, 2]
tokens_est: 949
concepts: ["pivot_longer", "pivot_wider", "tableau large et long", "joins", "inner_join", "left_join", "right_join", "full_join", "semi_join", "anti_join", "intersect union setdiff", "rbind cbind", "facteurs", "fct_reorder", "fct_reorder2"]
worker: haiku
reviewed_by: haiku-5.5
---

# Pivoter, fusionner, facteurs et combinaisons de tableaux
## À retenir

- `pivot_longer(cols = 1999:2001, names_to = "year", values_to = "cases")` passe d'un tableau large à un tableau long (p.2).
- `pivot_wider(names_from = "year", values_from = "cases")` passe d'un tableau long à un tableau large (p.2).
- Jointures : `inner_join(x, y)` garde les observations présentes dans x ET y ; `left_join(x, y)` garde toutes celles de x ; `right_join(x, y)` garde toutes celles de y ; `full_join(x, y)` garde toutes celles de x et y (p.2).
- `semi_join(x, y)` garde les lignes de x qui ont une correspondance dans y, sans ajouter de colonnes ; `anti_join(x, y)` garde celles qui n'en ont pas (p.2).
- Opérations d'ensembles : `intersect(data1, data2)` (observations communes), `union(data1, data2)` (observations uniques des deux), `setdiff(data1, data2)` (observations de x non présentes dans y) (p.2).
- `rbind(data1, data2)` combine par lignes ; `cbind(data1, data2)` combine par colonnes (p.2).
- Un facteur est un vecteur d'entiers associé à des étiquettes fixes appelées niveaux (`levels`) ; il se crée avec `factor(vector, levels = ...)` (p.2).
- `fct_reorder(f, x, fun)` réordonne les niveaux du facteur f selon les valeurs x (la fonction par défaut est la médiane) (p.2).
- `fct_reorder2(f, x, y)` réordonne les niveaux du facteur f selon les valeurs y associées aux plus grandes valeurs x, pour aligner couleurs et légende (p.2).

## Définitions

- **Tableau large (wide)** : une colonne par modalité (par exemple une colonne par année) (p.2).
- **Tableau long** : une ligne par observation et une colonne pour le nom de la variable et une pour la valeur (p.2).
- **Jointure (join)** : combinaison de deux tableaux à partir d'une clé commune (p.2).
- **Facteur** : vecteur d'entiers associé à des niveaux textuels fixes (p.2).
- **Niveaux (levels)** : étiquettes textuelles d'un facteur, dans un ordre défini (p.2).

## Faits, chiffres, dates, formules

- Exemple `pivot_longer` (p.2) : colonnes à transformer 1999:2001 ; nom de la colonne des anciens noms : year ; nom de la colonne des valeurs : cases.
- Exemple de jointure (p.2) : `flights2 %>% inner_join(airlines) %>% head()` ; de même avec `left_join`, `right_join`, `full_join`.
- Tableau de démonstration des jointures (p.2) : ID X1 pour x (1 a1, 2 a2) et ID X2 pour y (2 b1, 3 b2) ; `inner_join` renvoie la ligne 2 ; `left_join` renvoie les lignes 1 et 2 ; `right_join` renvoie les lignes 2 et 3 ; `full_join` renvoie les lignes 1, 2 et 3 ; `semi_join` renvoie la ligne 2 ; `anti_join` renvoie la ligne 1.
- Pour `fct_reorder`, la valeur par défaut de la fonction est la médiane (p.2).

## Schémas

- p.2 : schéma pivot_longer et pivot_wider, avec un tableau large et un tableau long (p.2).
- p.2 : schéma des jointures (inner, left, right, full, semi, anti) avec diagrammes de Venn et exemples de tableaux (p.2).
- p.2 : schémas intersect, union et setdiff avec deux tableaux V1 V2 (p.2).
- p.2 : schémas rbind et cbind (p.2).
- p.2 : comparaison avant et après fct_reorder2 (graphes de courbes par statut marital, colorés) (p.2).
