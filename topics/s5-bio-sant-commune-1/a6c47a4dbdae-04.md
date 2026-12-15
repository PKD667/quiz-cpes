---
id: a6c47a4dbdae-04
title: "Variabilité, évolution et quantification infectieuse"
course: s5-bio-sant-commune-1
source: "S5 Bio - Santé commune 1/Manuel de révision (brouillon non relu).pdf"
pages: [25, 28]
tokens_est: 1954
concepts: ["Taux d’erreur", "Quasi-espèce", "Dérive antigénique", "Cassure antigénique", "Titre infectieux", "MOI", "PRNT"]
worker: luna
reviewed_by: luna (autre agent)
origin: manuel de révision, brouillon IA non relu (pas le cours de l'enseignant)
---

# Variabilité, évolution et quantification infectieuse
## À retenir
- La variabilité oppose les épitopes de surface, soumis à la pression immunitaire, aux sites fonctionnels contraints; les cibles conservées constituent une voie de recherche antivirale. (p.25)
- Une quasi-espèce est un nuage de variants proches; un variant rare peut devenir majoritaire sous pression de traitement ou d'anticorps. (p.25)
- Dérive grippale = mutations ponctuelles continues; cassure = réassortiment brutal et peut produire une pandémie. (p.25)
- Le titre infectieux est $N/(dV)$ et dépend du système cellulaire; il n'est pas le nombre de particules physiques. (p.26-27)
- La MOI est un rapport moyen, avec distribution de Poisson; à MOI 1, 37 % des cellules restent non infectées. (p.27)
- PRNT mesure réduction des plages par anticorps neutralisants in vitro; il ne démontre pas à lui seul une protection in vivo. (p.27-28)
- L'erreur de comptage de plages suit approximativement Poisson, d'écart type $\sqrt N$ et erreur relative $1/\sqrt N$. (p.27-28)

## Définitions
- **Quasi-espèce** : nuage de variants génomiques proches constituant la population virale chez un hôte. (p.25)
- **Seuil d'erreur** : limite théorique de longueur génomique au-delà de laquelle l'information génétique se perd sous l'effet des erreurs. (p.25)
- **Mutagenèse létale** : stratégie visant à augmenter les mutations au-delà du seuil d'erreur. (p.25)
- **Recombinaison** : échange de séquences entre génomes coinfectant une cellule par changement de matrice en cours de copie. (p.25)
- **Réassortiment** : échange de segments génomiques entre virus à génome segmenté coinfectant une cellule. (p.25)
- **Dérive antigénique** : accumulation continue de mutations ponctuelles antigéniques sélectionnées par les anticorps. (p.25)
- **Cassure antigénique** : changement brusque lié au réassortiment, souvent acquisition d'un segment HA d'origine animale. (p.25)
- **Titre infectieux** : nombre d'unités capables de démarrer une infection dans un système donné, par volume. (p.26)
- **Unité formant plage (PFU)** : unité infectieuse donnant une plage de lyse dans le système de culture choisi. (p.26)
- **MOI** : rapport entre unités infectieuses ajoutées et nombre de cellules. (p.27)
- **Anticorps neutralisant** : anticorps supprimant l'infectiosité en se liant au virion. (p.27)
- **PRNT50/PRNT90** : inverse de la plus grande dilution sérique réduisant les plages d'au moins 50 %/90 %. (p.27)

## Faits, chiffres, dates, formules
- Seuil d'Eigen : longueur maximale de l'ordre de $\ln(\sigma)/\mu$; avec $\mu=10^{-4}, \sigma=10$, environ 23 kb. Molnupiravir; mécanisme analogue proposé pour ribavirine. (p.25)
- Recombinaison : SARS-CoV-2 recombinant; transcriptase inverse VIH change plusieurs fois de matrice entre les deux ARN du virion. Grippe : huit segments, $2^8=256$ combinaisons possibles. (p.25)
- Pandémies de grippe par cassure : 1957 H2N2, 1968 H3N2, 2009 H1N1 d'origine porcine. Dérive nécessite révision annuelle vaccin. (p.25)
- VIH non traité : environ $10^{10}$ virions/jour; erreur RT $3\times10^{-5}$/nucléotide/cycle; génome 9,2 kb. Mutant ponctuel donné ~ $10^{10}\times3\times10^{-5}\approx3\times10^5$/jour; double mutant donné ~9/jour; triple ~ $3\times10^{-4}$/jour. Justification trithérapie; hypothèses indépendance et absence de coût fitness surestiment les nombres. (p.25-26)
- Comptage physique : microscopie électronique, PCR quantitative copies de génome, ELISA ou hémagglutination; comptage infectieux varie de quelques particules à >$10^3$ particules physiques par unité infectieuse selon virus et test. (p.26)
- Plages : milieu semi-solide limite diffusion, plages issues d'unités infectieuses. $T(\mathrm{PFU/mL})=N/(dV)$, N plages, d dilution, V inoculum mL. Exemple $V=0,1$ mL; dilutions $10^{-4}$ tapis détruit, $10^{-5}$ 312 → $3,1\times10^8$ PFU/mL, $10^{-6}$ 31 → $3,1\times10^8$, $10^{-7}$ 4 → $4\times10^8$; titre retenu ~ $3\times10^8$. Écart-type $\sqrt N$; erreur relative $1/\sqrt N$: ~50 % pour 4, 18 % pour 31, 6 % pour 312. PCR fictive $6\times10^{10}$ copies/mL implique ~200 génomes/PFU. (p.26-27)
- MOI $m$ : $P(k)=e^{-m}m^k/k!$. m=1 : 37 % non infectées, 63 % infectées; m=3 : 5 % non infectées; m=5 : 0,7 %. MOI ≥5 infecte presque toutes les cellules ensemble pour cycle unique; faible MOI observe propagation multi-cycle. (p.27)
- La variabilité oppose les épitopes de surface, soumis à la pression immunitaire, aux sites fonctionnels contraints, comme le site de liaison au récepteur et les sites actifs enzymatiques. Les cibles conservées sont une voie de recherche antivirale; les vaccins grippaux visent les épitopes de surface et doivent être révisés. (p.25)
- Cycle unique synchrone à MOI élevée : éclipse = aucune particule infectieuse détectable dans cellules après désassemblage; latence = infection jusqu'au premier virion libéré; montée puis plateau. Burst size = titre final/nombre de cellules infectées : phage T4 100–200; picornavirus $10^3$–$10^4$ particules/cellule, faible fraction infectieuse. Cycle : dizaines de minutes phage, quelques heures picornavirus, journée ou plus virus lent. (p.27)
- Neutralisation : blocage liaison récepteur, blocage fusion/conformation métastable ou agrégation. Réduction (%)=$(N_0-N_s)/N_0\times100$. Exemple PRNT : témoin 60; sérum 1:100=3 (95 %), 1:400=18 (70 %), 1:1600=34 (43 %), 1:6400=57 (5 %); PRNT50 interpolé logarithmiquement ~1:1100; PRNT90 ~1:130. Témoin sérum non immun. Avec N0=60 écart-type ~8; une réduction de 15 % indiscernable du bruit. (p.27-28)
- Limites PRNT : souche et cellules influent; ne mesure ni cytotoxicité cellulaire, complément, phagocytose, cellules T ni anticorps muqueux; agrégation diminue plages; corrélat de protection seulement si établi pour la maladie. Pseudovirus à gène rapporteur : même principe, signal rapporteur. (p.28)

## Schémas
- Tableau de titrage par plages présentant dilutions, nombres de plages et titres calculés. (p.26)
- Tableau de dilution sérique et plages pour lecture du PRNT. (p.28)

## Pièges et controverses


- Les valeurs du modèle de mutations supposent taux uniforme et erreurs indépendantes; c'est une approximation. (p.24)
- Le titre de neutralisation in vitro n'est pas une preuve de protection in vivo; le nombre faible de plages accroît l'incertitude. (p.28)
