---
id: 92c35eecebff-01
title: "Gaussienne multivariée : densité, moyenne et covariance"
course: s6-maths-introduction-au-machine-learning
source: "S6 Maths - Introduction au machine learning/Complément probas - gaussienne multivariée/Cours 6 - Complément sur la Gaussienne multivariée.pdf"
pages: [1, 2]
tokens_est: 781
concepts: ["vecteur gaussien", "densité de la loi normale multivariée", "moyenne", "matrice de covariance", "matrice symétrique semi-définie positive", "lignes de niveau", "cercles et ellipses", "carte de chaleur"]
worker: haiku
reviewed_by: haiku-5.5
---

# Gaussienne multivariée : densité, moyenne et covariance
## À retenir
- La gaussienne multivariée généralise la loi normale à $d$ dimensions : elle est entièrement déterminée par sa moyenne $\mu$ et sa matrice de covariance $\Sigma$. (p.1)
- La matrice de covariance $\Sigma$ est symétrique et semi-définie positive. (p.1)
- La densité de $\mathcal N(\mu,\Sigma)$ ne dépend que de $\mu$ et de $\Sigma$ ; ses lignes de niveau sont circulaires seulement si $\Sigma = \sigma^2 I$ ; ellipses sinon (une $\Sigma$ diagonale à variances inégales donne des ellipses alignées sur les axes) (p.1, p.2)
- Pour $\Sigma$ non diagonale, l'équation des lignes de niveau définit une ellipse. (p.2)
- Une carte de chaleur de la densité donne un dôme centré en $\mu$, plus ou moins pointu et circulaire selon $\Sigma$. (p.2)

## Définitions
- **vecteur gaussien (gaussienne multivariée)** : vecteur $X \in \mathbb R^d$ dont la densité est celle de la loi normale en dimension $d$ ; il généralise la gaussienne unidimensionnelle. (p.1)
- **moyenne** du vecteur : $\mu = \mathbb E[X]$, vecteur des espérances des coordonnées. (p.1)
- **matrice de covariance** : $\Sigma = \mathbb E[(X-\mu)(X-\mu)^T]$, de coefficients $\Sigma_{ij} = \mathrm{Cov}(X_i,X_j)$. (p.1)
- **lignes de niveau** de la densité : ensembles des $x$ où la densité est constante. (p.2)

## Faits, chiffres, dates, formules
- Densité d'un vecteur gaussien $\mathcal N(\mu,\Sigma)$ en dimension $d$ : $f(x)=\dfrac{1}{(2\pi)^{d/2}\sqrt{\det\Sigma}}\exp\!\left(-\tfrac12 (x-\mu)^T\Sigma^{-1}(x-\mu)\right)$. (p.1)
- Cas $\Sigma = \sigma^2 I$ : lignes de niveau circulaires (cas diagonal). (p.2)
- Pour $\Sigma$ générale, $(x-\mu)^T\Sigma^{-1}(x-\mu) = C$ définit une ellipse, $C$ étant une constante. (p.2)
- Covariance symétrique : $\mathrm{Cov}(X_i,X_j)=\mathrm{Cov}(X_j,X_i)$ ; positivité : $u^T\Sigma u = \mathrm{Var}(u^TX) \ge 0$ pour tout $u\in\mathbb R^d$. (p.1)
- Les figures utilisent un code couleur allant du jaune clair (valeurs faibles) au rouge foncé (valeurs élevées). (p.2)

## Schémas
- Page 2, figure 1 : lignes de niveau circulaires dans le cas où $\Sigma = \sigma^2 I$, centrées en $\mu$. (p.2)
- Page 2, figure 2 : lignes de niveau elliptiques quand $\Sigma$ n'est pas diagonale. (p.2)
- Page 2, figure 3 : carte de chaleur de la densité, avec un dôme centré en $\mu$ ; code couleur du jaune clair (faible) au rouge foncé (élevé). (p.2)

## Pièges et controverses


- Le vecteur gaussien est entièrement déterminé par ses deux premiers moments, ce n'est pas le cas de toutes les lois. (p.1)
