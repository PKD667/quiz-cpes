---
id: a5b8a5ecb6fd-01
title: "Filtrer, trier, sélectionner, transformer et grouper"
course: s5-info-introduction-r
source: "S5 Info - Introduction à R/Généralités/Resume 3 -Data manipulation.pdf"
pages: [1, 1]
tokens_est: 773
concepts: ["filter", "arrange", "select", "mutate", "opérateurs de filtrage", "pipe %>%", "quand ne pas utiliser le pipe", "group_by", "summarise", "ungroup", "min_rank"]
worker: haiku
reviewed_by: haiku-5.5
---

# Filtrer, trier, sélectionner, transformer et grouper
## À retenir

- Les fonctions principales du tidyverse pour manipuler les tableaux : `filter()` (lignes), `arrange()` (tri), `select()` (colonnes), `mutate()` (nouvelles colonnes), `summarise()` (résumés) (p.1).
- Filtrer sur plusieurs colonnes avec les opérateurs logiques `&` (et), `|` (ou), `xor()` (p.1).
- L'opérateur pipe `%>%` (raccourci Ctrl+Maj+M) enchaîne les opérations : `x %>% f(y)` équivaut à `f(x, y)` (p.1).
- Quand ne pas utiliser le pipe : si le pipe dépasse une dizaine d'étapes (créer des fonctions intermédiaires), s'il y a plusieurs entrées ou sorties, ou si l'on combine deux objets ou plus (p.1).
- Pour grouper : `group_by()` puis `summarise()` ; `ungroup()` supprime le regroupement (p.1).
- Exemple de pipe : `mutate(most_delay = min_rank(desc(dep_delay)))`, `filter(most_delay < 10)`, `arrange(most_delay)` pour les 10 vols les plus en retard (p.1).

## Définitions

- **Pipe (`%>%`)** : opérateur qui passe le résultat de gauche comme premier argument de la fonction à droite (p.1).
- **Opérateur de filtrage** : `>`, `>=`, `<`, `<=`, `==`, `!=`, `%in%` (appartient à), `is.na`, `!is.na` (p.1).
- **`group_by()`** : regroupe les données par une ou plusieurs colonnes pour les calculs suivants (p.1).
- **`min_rank()`** : donne un rang à chaque valeur (p.1).

## Faits, chiffres, dates, formules

- Syntaxe (p.1) : `filtered_dataframe <- filter(data, data$col == "condition1")` ; `select(flights, year:day)` ; `select(flights, -(year:day))` ; `select(flights, Y = year, M = month, D = day)` ; `arrange(data, desc(data$col))` ; `arrange(data, data$col1, desc(data$col2))` ; `mutate(data, data$new1 = function(data$col2))`.
- Opérateurs (p.1) : `>` strictement supérieur ; `>=` supérieur ou égal ; `<` strictement inférieur ; `<=` inférieur ou égal ; `==` égal ; `!=` différent ; `%in%` appartient à ; `is.na`, `!is.na`.
- Logique (p.1) : `x & !y`, `x & y`, `!x & y`, `x | y`, `xor(x, y)`, `y`.
- `summarise(data, newcol = (col1, na.rm = TRUE))` : `na.rm = TRUE` ignore les valeurs manquantes (p.1).
- `group_by(data, col1, col2, col3)` : regroupe ; la fonction de calcul prend la colonne utilisée pour générer la nouvelle colonne (p.1).

## Schémas

- p.1 : schéma de select, filter, arrange, mutate, summarise (flèches d'un tableau à l'autre) (p.1).
- p.1 : diagramme des opérateurs logiques en diagrammes de Venn (p.1).
- p.1 : schéma du pipe (image « %>% This is a pipe ») et exemple de code (p.1).
- p.1 : schéma group_by puis summarise (p.1).
