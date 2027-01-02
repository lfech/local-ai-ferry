# Controllable parameter subspaces with minimal collateral change

2026-12-30 · Lukas · Original proposal, exported unchanged except that the diagram was redrawn.

**Status: done.** The study ran on 2026-12-30 and is closed. The proposal below is unchanged; the measured
outcome is in [Results](#results), and how the code implements the proposal is in the
[method document](https://github.com/lfech/lotse/blob/9ff052b/docs/controllable-subspaces.md). Its findings carry on in [Lotse](../collateral-aware-training.md).

**Code:** removed from the tree; the last commit that has it is `9ff052b`, and the commands and paths below refer to it.

## Core question

Can we identify internally localized parameter subspaces that have high controllability over a desired change in the output distribution, and use local geometric information and temporal feedback to optimize them with minimal collateral change?

There are two routes to such a subspace. They can be tested separately or combined.

- **Route A, find and control.** Keep the weights as they are. Search for a small subspace that can produce the desired output change, then optimize inside it.
- **Route B, rearrange first.** Re-express the weights with a published algorithm, so that one semantic topic has the least cross-correlation with everything else. Then test whether the topic’s block is easier to control.

The main hypothesis is that, at equal target improvement and equal compute, a subspace chosen by controllability per unit of collateral change causes less collateral change than one chosen by gradient size, by activation size or at random.

The second hypothesis is that Route B makes the Route A subspace smaller or more stable. This is not guaranteed: a rearrangement that leaves the model’s function unchanged cannot by itself remove any functional entanglement.

Both are research hypotheses, not results. The scope is small open Transformer language models.

## Reference space: word closeness

Semantic closeness has several standard definitions, and they disagree. One must be fixed before any experiment, because the topic, the target and the collateral measure all depend on it.

Two disagreements matter here:

- **Similarity is not relatedness.** [SimLex-999](https://arxiv.org/abs/1408.3456) scores genuine similarity, so associated pairs such as *movie* and *theater* score low. A topic needs relatedness. Topics here group related words, so human relatedness ratings (WordSim-353, MEN) are the standard, not SimLex-999.
- **Plain cosine depends on scaling.** [Steck et al.](https://arxiv.org/abs/2403.05440) show that cosine similarity of learned embeddings can be arbitrary for some models.

**First candidate.** Let γ(w) be the model’s output (unembedding) vector for word w, and m the vocabulary mean. Closeness is the cosine after whitening by the covariance of those vectors:

```latex
s(a,b)=\frac{\tilde\gamma_a^\top\tilde\gamma_b}{\lVert\tilde\gamma_a\rVert\,\lVert\tilde\gamma_b\rVert},\qquad \tilde\gamma_w=\mathrm{Cov}(\gamma)^{-1/2}\,(\gamma_w-m)
```

This uses the simplest case of the causal inner product of [Park et al.](https://arxiv.org/html/2311.03658v2). That theory assumes concepts that can vary independently, so it motivates the choice but does not prove it is right for topics.

**Choosing the best definition.** The definition that best matches human relatedness wins. Score each candidate by its Spearman correlation with the ratings: choose on one half of the word pairs, confirm on the other half.

| Candidate for s(a,b) | Source | Why include it |
| --- | --- | --- |
| Whitened output vectors | The model | Matches the geometry of its predictions |
| Raw cosine of output vectors | The model | Simple baseline |
| Word co-occurrence (PPMI) in a public corpus | External | Measures shared contexts directly |
| Published word vectors, such as GloVe | External | Standard and reproducible |
| Weighted mix of the best internal and external candidate | Both | May combine their strengths |

If two candidates tie within their confidence intervals, take the external one. A topic defined by the model’s own vectors is partly circular, because the same model is then being changed. Agreement between human raters limits how high any score can go, so report it next to the result.

**From closeness to a topic.**

1. Choose seed words, for example ten cooking terms.
2. Add the nearest words under s(a,b). This gives the topic set.
3. Match each topic word with a control word of similar frequency and part of speech.
4. Take contexts where the model puts high next-word probability on the topic set. These are the topic contexts, and the rest are the reference contexts.

**Check before use.** The topic set must stay largely the same when seeds are resampled. If it does not, change the definition before going further.

## Shared criterion: controllability per unit of collateral change

Both routes score a direction by the same ratio: how much it moves the target, divided by how much it disturbs everything else.

Let R be a candidate region with parameters θ\_R, and let d be the desired change in the target logits. J\_T is the Jacobian of the target logits with respect to θ\_R. The collateral metric C is the Fisher matrix on a reference set, plus damping:

```latex
C = \mathbb{E}_{x\sim D_{ref}}\left[J(x)^\top\left(\mathrm{diag}(p)-pp^\top\right)J(x)\right]+\mu I
```

C is the right measure of collateral change because, for a small step, the KL divergence between the old and new model on the reference set is half of the squared step length under the Fisher matrix.

The smallest-collateral step that produces d, to first order, is:

```latex
\Delta\theta_R^{*}=C^{-1}J_T^\top\left(J_T C^{-1}J_T^\top\right)^{+}d
```

Its cost defines the controllability of the region. A lower cost means better control:

```latex
\kappa_R(d)=\tfrac12\,d^\top\left(J_T C^{-1}J_T^\top\right)^{+}d
```

The matrix J\_T C⁻¹ J\_Tᵀ plays the role of a one-step output controllability Gramian from control theory. If d lies partly outside its range, the region cannot produce that part of the change at all, and the unreachable share must be reported.

The best directions inside the region solve a generalized eigenvalue problem:

```latex
J_T^\top W J_T\,u=\lambda\,C\,u
```

W weights the target logits. The top k eigenvectors form the subspace U\_R. Each eigenvalue λ is that direction’s target effect per unit of collateral change.

Regions may only be compared at equal size and equal rank k. A larger region almost always looks more controllable, simply because it has more parameters.

A numerical check on random matrices, not on a language model, confirmed the closed-form cost, the link to the eigenvalue problem and the KL approximation.

## Route A: find the subspace, then control it

### Localize

1. Shortlist layers, attention heads and MLP neuron groups by gradient size. This step only saves compute.
2. Compute κ\_R for each shortlisted region at equal size, on several batches.
3. Take a small real step in the best regions. Compare the predicted and the observed change in both target and collateral.
4. Keep a region only if the prediction holds on contexts that were not used to choose it.

Localization by attribution alone is not enough. [Hase et al.](https://arxiv.org/abs/2301.04213) found that causal-tracing results had almost no correlation with how well an edit at that location worked. The region is therefore ranked by controllability, not by where information appears to be stored.

### Use local geometry

The update stays inside the subspace, Δθ = U\_R v. The metric is C restricted to that subspace, a small k × k matrix. Fisher-vector products and a Lanczos solver supply it without forming the full matrix.

### Use temporal feedback

The controller tracks two things over time: the remaining target error e, and the total displacement a from the starting weights.

```latex
\begin{aligned}
e_{t+1}&=e_t-B_t v_t+w_t, & B_t&=J_T U_t\\
a_{t+1}&=a_t+U_t v_t &&
\end{aligned}
```

Here w is the error of the linear model. The updates v minimize the remaining error plus the accumulated collateral:

```latex
\min_{v_1,\dots,v_T}\ \sum_{t}\left(e_t^\top W e_t+\rho\,a_t^\top C\,a_t\right)
```

This is a standard linear-quadratic control problem. Feedback enters in three ways:

- **Correct the model.** Compare observed and predicted logit changes, and correct B with a Broyden update.
- **Adjust the step.** Raise damping when observed collateral exceeds its prediction, and lower it when the two agree.
- **Refresh the subspace.** Recompute U\_R when its angle to a freshly estimated subspace passes a set limit.

If the prediction fails repeatedly, the controller skips the step and falls back to the baseline optimizer.

## Route B: rearrange the weights first

The goal is a basis in which one block of coordinates carries the topic and is as uncorrelated as possible with the rest.

### What “least cross-correlation” means

Let h be the activations of a layer, split into a topic block T with k dimensions and a rest block N. Cross-correlation is the mean squared canonical correlation between the two blocks:

```latex
\rho^2(T,N)=\tfrac1k\left\lVert\Sigma_{TT}^{-1/2}\,\Sigma_{TN}\,\Sigma_{NN}^{-1/2}\right\rVert_F^2
```

**Low cross-correlation alone proves nothing.** Any set of principal components has zero correlation with the remaining ones, whatever they mean. The topic block must therefore also pass two other tests:

- **Concentration:** the share of topic-specific variance inside the block, compared with blocks for control words.
- **Functional separation:** changing the block moves topic words and leaves reference contexts alone.

### Published algorithms and what each can do

| Algorithm | Keeps the model’s function | Effect on cross-correlation | Role here |
| --- | --- | --- | --- |
| Neuron permutation ([Git Re-Basin](https://arxiv.org/abs/2209.04836)) | Yes | None: it only reorders the entries | Place topic neurons side by side |
| PCA rotation ([SliceGPT](https://arxiv.org/abs/2401.15024)) | Yes, with RMSNorm or converted LayerNorm | Zero over all contexts, but blind to topic | Baseline |
| Generalized eigenvectors of topic and reference covariance (textbook method) | Only with an adapted norm layer | Zero in topic and reference contexts at once | Main candidate |
| [LEACE](https://arxiv.org/abs/2306.03819) concept erasure | No: it removes the topic | Zero covariance with the topic label | Control: shows what is lost without the topic |
| [Stochastic Parameter Decomposition](https://arxiv.org/abs/2506.20790) | Approximately | Not its objective | Alternative way to find weight components |
| [Brain-Inspired Modular Training](https://arxiv.org/abs/2305.08746) | No: it changes training | Indirect, through a wiring cost | Later comparison, small models only |

### Recommended algorithm

Solve the generalized eigenvalue problem for the topic covariance Σ\_topic and the reference covariance Σ\_ref:

```latex
\Sigma_{topic}\,v=\lambda\,(\Sigma_{ref}+\varepsilon I)\,v
```

1. Take the top k eigenvectors as the topic directions.
2. Turn them into an orthonormal basis and complete it to a full rotation Q.
3. Apply Q to every weight matrix that reads from or writes to the residual stream, as SliceGPT does.
4. Permute MLP neurons so that those most aligned with the topic block sit together.
5. Measure cross-correlation, concentration and functional separation again.

Step 2 has a cost. The raw eigenvectors remove the cross-correlation exactly but are not orthogonal, and RMSNorm only commutes with orthogonal maps. The rotation keeps the function exact but leaves some cross-correlation, which must be reported.

Use one Q for the whole model at first, computed from covariances pooled over layers. A different Q per layer fits each layer better but needs an extra linear map in every skip connection.

### What rearranging can and cannot gain

A function-preserving rotation leaves the controllability of a whole layer unchanged. It can help only methods that depend on the axes: a diagonal Fisher matrix, AdamW, or selecting whole rows and neurons. Route B should be judged on exactly those.

## How the parts fit together

```mermaid
flowchart LR
  A[Define topic<br>and target change] --> B[Rearrange weights<br>Route B, optional]
  B --> C[Shortlist regions<br>by gradient size]
  C --> D[Rank regions<br>by controllability]
  D --> E[Build subspace<br>top k eigenvectors]
  E --> F[Solve the step<br>least collateral]
  F --> G[Apply and measure<br>target and collateral]
  G --> H[Stop and report<br>target met or budget]
  G -- feedback, every step --> F
  G -- refresh when the subspace drifts --> E
  style B stroke-dasharray: 5 4
```

Route A runs with or without the dashed step, so the value of rearranging can be measured directly.

## Experiments

Each stage answers one question and has a result that would end it. Start with a 2 to 4 layer Transformer and a small vocabulary, where the Fisher matrix can be computed exactly. Move to a small open model only after Stage 3.

| Stage | Question | Compare against | Stop or revise if |
| --- | --- | --- | --- |
| 0. Reference space | Is the topic definition stable and close to human relatedness? | All five candidate definitions, WordNet distance | Topic sets change with the seeds |
| 1. Localization | Does κ\_R predict the collateral of a real update? | Gradient size, gradient × activation, causal tracing, random regions of equal size | κ\_R ranks regions no better than gradient size |
| 2. Geometry | Does the reference Fisher metric lower collateral at equal target change? | Euclidean step, diagonal Fisher, null-space projection | No gain over diagonal Fisher |
| 3. Feedback | Does the controller beat simple step rules? | Fixed step, momentum, Levenberg-Marquardt damping | No gain over damping alone |
| 4. Rearrangement | Does Route B shrink the subspace or improve axis-based methods? | No rearrangement, PCA rotation, random rotation | No gain over a random rotation |
| 5. Combination | Do the parts add up on a small open model? | AdamW, LoRA, each part alone | The best single part does as well |

### Main measure

Report collateral KL at a fixed target change, with compute held equal. Also report it as a curve over semantic distance: words in the topic, close to the topic, and far from it. Collateral on close words is the hardest case, and an average would hide it.

### Other measures

- Unreachable share of the desired change
- Predicted against observed change, for target and collateral
- Cross-correlation, concentration and functional separation (Route B)
- Subspace stability across seeds, as principal angles
- Loss on unrelated tasks, wall-clock time and Fisher-vector products

### Design rules

- At least 5 seeds and 10 topics, with paired confidence intervals
- Separate contexts for choosing regions, tuning and testing
- Success thresholds written down before each stage starts

## Closest prior work

Every ingredient is published. What may be new is the combination: ranking weight regions by output controllability against a reference Fisher metric, then steering the update with measured feedback. This rests on a short search, not a systematic review.

| Work | What it already does | What this proposal adds |
| --- | --- | --- |
| [Fisher-IRG](https://arxiv.org/abs/2609.36458) (Sep 2026) | Uses a generalized eigenvalue problem on two Fisher matrices to find directions in activations; the model stays frozen | The same type of criterion in weight space, used for updates |
| [FisherEdit](https://arxiv.org/abs/2610.25914) (Oct 2026) | Edits facts with a diagonal Fisher penalty on the update | Choice of region, a non-diagonal metric in the subspace, feedback |
| [StratEdit](https://arxiv.org/abs/2612.04220) (Dec 2026) | Edits weights along top Fisher eigenvectors, with the step size set by a KL target | A separate collateral metric and a chosen output target |
| [AlphaEdit](https://arxiv.org/abs/2410.02355) (ICLR 2025) | Projects edits onto the null space of preserved knowledge | A graded cost in place of a hard projection |
| [Gradient Projection Memory](https://arxiv.org/abs/2103.09762) (2021) | Keeps new updates orthogonal to directions important for past tasks | Control toward a specific output change |

FisherEdit also reports that AlphaEdit’s projection is close to the identity and contributes little in its tests. Null-space projection is therefore a baseline here, not the main method.

## Risks

- **The topic may not be separable.** If the model stores many features in shared directions, no rotation will isolate one topic. A flat eigenvalue spectrum in Route B would show this.
- **The linear model may fail.** All closed forms hold for small steps only.
- **Reference data decides what counts as collateral.** Damage outside the reference set goes unseen, so testing needs contexts from other sources.
- **Cost may cancel the gain.** Fisher-vector products and interventions count toward the compute budget.
- **Close words may always move.** Some collateral near the topic can be correct generalization, so it needs its own label.

## Changes from Version 3

Version 3 was titled Region-aware Geometric State-Space Optimization (RG-GSSO). Its three components remain, with sharper jobs.

| Version 3 | This version | Reason |
| --- | --- | --- |
| Reverse Activation Mapper ranks regions by sensitivity | Sensitivity only shortlists; controllability ranks | Sensitivity does not show that a region can be changed cleanly |
| One local metric for the region | Separate target and reference metrics | A single metric also penalizes the movement the target needs |
| Preservation as a loss term | Preservation as the metric C | The gradient of that KL term is zero at the starting weights, so it cannot guide the first step |
| Controller state is a list of features | State is remaining error and total displacement | The controller now has a defined objective and simple baselines |
| Geodesic correction | Short second-order steps | An exact geodesic is not needed to test the core question |
| No rearrangement | Route B | Part of the new core question |

## Sources

Main text or methods consulted:

- [Park et al., The Linear Representation Hypothesis and the Geometry of Large Language Models](https://arxiv.org/html/2311.03658v2)
- [Ashkboos et al., SliceGPT](https://arxiv.org/abs/2401.15024)
- [FisherEdit: Fisher Information Guided Knowledge Editing](https://arxiv.org/abs/2610.25914)
- [Fisher-IRG: Fisher-Induced Local Invariant Representation Geometry](https://arxiv.org/abs/2609.36458)
- [StratEdit: Static Weight Edits](https://arxiv.org/abs/2612.04220)

Abstract or search excerpt only:

- [Hase et al., Does Localization Inform Editing?](https://arxiv.org/abs/2301.04213)
- [Fang et al., AlphaEdit](https://arxiv.org/abs/2410.02355)
- [Saha et al., Gradient Projection Memory](https://arxiv.org/abs/2103.09762)
- [Belrose et al., LEACE](https://arxiv.org/abs/2306.03819)
- [Bushnaq et al., Stochastic Parameter Decomposition](https://arxiv.org/abs/2506.20790)
- [Ainsworth et al., Git Re-Basin](https://arxiv.org/abs/2209.04836)
- [Liu et al., Brain-Inspired Modular Training](https://arxiv.org/abs/2305.08746)
- [Hill et al., SimLex-999](https://arxiv.org/abs/1408.3456)
- [Steck et al., Is Cosine-Similarity of Embeddings Really About Similarity?](https://arxiv.org/abs/2403.05440)

The control, Lanczos, Broyden and generalized eigenvalue methods are standard textbook material and are not cited to a specific source.

## Results

Main study of 2026-12-30: 10 topics x 5 seeds on SmolLM2-135M, all 50 runs finished. The thresholds were written before
the first of these runs. Lower KL means fewer side effects on ordinary text.

### Verdict

| Stage | Threshold | Result | Met? |
| --- | --- | --- | --- |
| 0. Words | Topic overlap at least 0.5 for every topic | 0.74 to 0.87 | Yes |
| 1. Localization | The cost ranks regions better than gradient size | Rank correlation 0.953 against 0.183; lead 0.770 [0.695, 0.838] | Yes |
| 2. Geometry | Fisher metric with prior at most 0.9 x the diagonal one | 0.210 [0.138, 0.318] | Yes |
| 3. Feedback | Less KL than damping alone | 1.052 [0.996, 1.134] | **No** |
| 4. Rearrangement | Topic basis better than a random one | 0.984 [0.972, 0.996] with the diagonal metric | Formally yes, **no practical use** |
| 5. Combination | All parts better than each part, AdamW and LoRA | LoRA in the same region: 0.972 [0.825, 1.141] | **No** |

**The main hypothesis holds within the limits below, except that "at equal compute" was not tested.** Choosing a region
by its controllability per unit of collateral gives far fewer side effects than choosing by gradient size or at random.
**The second hypothesis is not supported**: rearranging the weights gives no benefit over leaving them alone.

### What the numbers say

- **The region matters most.** The chosen region has 0.061 [0.042, 0.089] times the KL of random regions. The region with
  the largest gradient is worse than random: 1.916 [1.478, 2.504].
- **The cheap score comes close, but not all the way.** Gradient x activation reaches 0.081 [0.052, 0.128] times random.
  In direct comparison, the region chosen by the cross-fitted cost has 0.755 [0.560, 0.972] times its KL. This comparison
  was added after the study and has no threshold.
- **The prior is what makes the Fisher metric work.** With plain damping, it is no better than the diagonal metric:
  1.219 [0.611, 2.804].
- **Feedback does not pay off.** It needs less backward compute than damping, but its KL is not lower. Several steps
  instead of one jump save about 10 %, and the simplest step rule does as well as the others.
- **LoRA is as good as the full method** in the region that the method found. AdamW is worse: the method has 0.681
  [0.575, 0.796] times its KL.
- **Rotations hurt.** The topic basis beats a random one by 1.6 %, but the unrotated weights beat the topic basis: with the
  diagonal metric, the topic basis has 1.459 [1.375, 1.547] times their KL. One finding points the other way: existing
  neurons aligned with the topic block have 0.532 [0.469, 0.604] times the KL of random neurons in the same layer.

### Limits

- **Mostly one place.** 48 of 50 chosen regions are MLP neurons, and 44 of 50 are in the last layer (29). There, an edit acts
  almost directly on the output. Whether the method helps in earlier layers is open.
- **Only 32 of 990 regions** are compared per run: 16 with the largest gradient and 16 random ones.
- **The cost ranks, but does not predict the size.** Measured KL is 4.5 times the predicted one. Only 42 % of small steps
  have an effect within a factor of two of the prediction on unseen contexts.
- **Compute is not equal** between methods, only the tuning budget.
- One small model, one kind of edit, and KL on two text sources as the only measure of side effects.

### Full report

Output of `lotse-lab subspaces report`. Comparisons with gradient x activation and with the unrotated weights, and the
places of the chosen regions, come from [extra_comparisons.py](https://github.com/lfech/lotse/blob/9ff052b/scripts/extra_comparisons.py).

50 runs, 10 topics. Intervals: 95 % bootstrap over topics.

#### Stage 0: word closeness

| Definition | Choosing half | Confirming half |
| --- | --- | --- |
| whitened output vectors | 0.70 | 0.71 [0.67, 0.76] |
| raw output vectors | 0.34 | 0.31 [0.23, 0.39] |
| co-occurrence (PPMI) | 0.57 | 0.58 [0.52, 0.64] |
| GloVe | 0.61 | 0.64 [0.58, 0.70] |
| mix 50% whitened output vectors + GloVe | 0.73 | 0.76 [0.72, 0.80] |

Chosen: mix 50% whitened output vectors + GloVe.

#### Stage 1: localization (change of -1 nat)

| Score | Spearman with real collateral, all regions | Shortlisted regions only | Lead over gradient size | KL of the chosen region relative to random ones | Choices that never reach the target |
| --- | --- | --- | --- | --- | --- |
| cross-fitted cost | 0.953 [0.945, 0.962] | 0.943 [0.931, 0.952] | 0.770 [0.695, 0.838] | 0.061 [0.042, 0.089] | 0 |
| cost | 0.847 [0.827, 0.864] | 0.913 [0.883, 0.935] | 0.664 [0.596, 0.732] | 0.064 [0.044, 0.094] | 0 |
| gradient size | 0.183 [0.118, 0.256] | -0.211 [-0.307, -0.127] | 0.000 [0.000, 0.000] | 1.916 [1.478, 2.504] | 0 |
| gradient x activation | 0.350 [0.286, 0.415] | 0.421 [0.338, 0.485] | 0.167 [0.127, 0.209] | 0.081 [0.052, 0.128] | 0 |
| ablation effect | 0.083 [-0.027, 0.200] | -0.229 [-0.383, -0.072] | -0.100 [-0.159, -0.042] | 0.340 [0.103, 1.186] | 0 |

Regions that never reach the target: 0 %. Small steps whose effect on unseen contexts is within a factor of two of the prediction: 42 %. Observed over predicted collateral (geometric mean): 4.5.

#### Stage 2: geometry (change of -1 nat)

| Method | Collateral KL (1e-3 nats) | Other source | Target change | Runs without result | KL relative to diagonal Fisher | The same, corrected for the target change |
| --- | --- | --- | --- | --- | --- | --- |
| Fisher, EK-FAC prior | 0.269 | 0.164 | -1.05 | 0 | 0.210 [0.138, 0.318] | 0.176 [0.108, 0.283] |
| Fisher, plain damping | 1.563 | 1.453 | -1.01 | 0 | 1.219 [0.611, 2.804] | 1.060 [0.465, 2.906] |
| Euclidean | 8.981 | 8.112 | -1.00 | 0 | 7.005 [3.555, 16.773] | 6.098 [2.705, 17.856] |
| diagonal Fisher | 1.282 | 0.751 | -0.97 | 0 | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| null space | 1.595 | 1.512 | -1.01 | 0 | 1.244 [0.620, 2.870] | 1.086 [0.474, 3.011] |

#### Stage 3: feedback (change of -3 nats)

| Method | Collateral KL (1e-3 nats) | Other source | Target change | Runs without result | KL relative to damping | The same, corrected for the target change |
| --- | --- | --- | --- | --- | --- | --- |
| one shot | 3.136 | 2.245 | -3.12 | 0 | 1.104 [1.038, 1.201] | 1.118 [1.037, 1.226] |
| fixed step | 2.828 | 2.010 | -3.16 | 0 | 0.996 [0.989, 1.002] | 0.997 [0.988, 1.006] |
| momentum | 2.821 | 2.002 | -3.15 | 0 | 0.993 [0.987, 0.998] | 0.996 [0.989, 1.000] |
| damping | 2.840 | 2.013 | -3.16 | 0 | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| feedback | 2.987 | 2.111 | -3.12 | 0 | 1.052 [0.996, 1.134] | 1.073 [1.008, 1.164] |

Compute per setting, without the shared cost of the sketch (512 windows forward and backward per region):

| Rule | Forward (window-layers) | Backward | Seconds |
| --- | --- | --- | --- |
| one shot | 0 | 0 | 0.0 |
| fixed step | 476 | 476 | 0.4 |
| momentum | 476 | 476 | 0.4 |
| damping | 2067 | 400 | 0.8 |
| feedback | 1853 | 162 | 0.6 |
| AdamW, same region | 2661 | 2381 | 1.2 |
| LoRA, same region | 2669 | 2381 | 1.2 |

#### Stage 4: rearrangement (change of -1 nat)

| Basis | Cross-correlation | Concentration | Target change / KL when the block is frozen | Diagonal metric, KL relative to random | 64 selected coordinates, KL relative to random |
| --- | --- | --- | --- | --- | --- |
| none | -0.000 | -0.00 | -0.00 / -0.0000 | 0.675 [0.639, 0.713] | 0.704 [0.589, 0.849] |
| random | 0.566 | 1.00 | -0.92 / 0.3836 | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| PCA | 0.000 | 0.84 | -6.76 / 4.9405 | 0.935 [0.917, 0.954] | 0.970 [0.854, 1.122] |
| topic | 0.337 | 5.89 | -0.79 / 0.0289 | 0.984 [0.972, 0.996] | 0.852 [0.709, 1.050] |

Largest probability gap after rotating the real model: 1.9e-5. Spread of the full-metric cost over the four bases: 4.0e-7. First over sixteenth eigenvalue of the topic problem: 3.5.

Neurons aligned with the topic block against random neurons of the same layer: predicted cost 0.551 [0.505, 0.601], real collateral 0.532 [0.469, 0.604].

#### Stage 5: combination (change of -3 nats)

| Method | Collateral KL (1e-3 nats) | Other source | Target change | Runs without result | KL relative to AdamW, same region | The same, corrected for the target change |
| --- | --- | --- | --- | --- | --- | --- |
| AdamW, same region | 4.383 | 3.530 | -3.22 | 0 | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| LoRA, same region | 3.072 | 2.098 | -3.13 | 0 | 0.701 [0.580, 0.819] | 0.749 [0.600, 0.889] |
| region only | 76.135 | 70.536 | -2.98 | 0 | 17.369 [14.385, 22.017] | 19.510 [15.288, 28.467] |
| metric only | 105.834 | 88.070 | -2.98 | 0 | 24.145 [17.375, 32.148] | 27.119 [19.803, 36.406] |
| feedback only | 182.927 | 169.085 | -2.96 | 0 | 41.732 [29.374, 56.920] | 47.131 [33.184, 68.227] |
| all parts | 2.987 | 2.111 | -3.12 | 0 | 0.681 [0.575, 0.796] | 0.716 [0.599, 0.826] |

| All parts relative to | KL ratio | Corrected for the target change | Pairs |
| --- | --- | --- | --- |
| region only | 0.039 [0.028, 0.052] | 0.037 [0.025, 0.050] | 50 of 50 |
| metric only | 0.028 [0.019, 0.042] | 0.026 [0.018, 0.038] | 50 of 50 |
| feedback only | 0.016 [0.011, 0.024] | 0.015 [0.010, 0.023] | 50 of 50 |
| AdamW, same region | 0.681 [0.575, 0.796] | 0.716 [0.599, 0.826] | 50 of 50 |
| LoRA, same region | 0.972 [0.825, 1.141] | 0.956 [0.826, 1.098] | 50 of 50 |

Collateral KL by class of the predicted token (1e-3 nats):

| Method | Topic | Close | Control | Far | Other |
| --- | --- | --- | --- | --- | --- |
| all parts | 0.5442 | 0.3348 | 0.0036 | 1.1075 | 0.8178 |
| AdamW, same region | 0.4868 | 0.3354 | 0.0056 | 1.8351 | 1.5764 |
| LoRA, same region | 0.4630 | 0.2750 | 0.0036 | 1.1397 | 1.0140 |
| metric only | 1.1834 | 4.6086 | 0.1722 | 49.9136 | 49.4361 |

Mean time per run: 100 s.
