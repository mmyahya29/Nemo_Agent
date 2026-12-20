# From scraped articles to six news sections

**The selected RoBERTa classifier assigned the frozen teacher’s category to 16,125 of 17,669 held-out articles (91.26%). Macro-F1 was 90.62%.** This was the first of the four reported configurations to exceed 90% on both validation and test. The project began with ten sections. Two changes shaped the final design: collecting independent stories for small categories and merging distinctions that the teacher and classifier repeatedly struggled to make.

![Ten-stage workflow from collection through classification](presentation_assets/workflow.png)

## 01 · Collect articles

**Two corpora have different origins.** For the baseline, we imported 115,227 supplied accepted records. The importer mapped the source URL, publisher domain, title and body into a common CSV schema, preserved each article ID, and kept the supplied AI category as reference metadata. For a missing domain it used the URL hostname. It restored paragraph breaks from the source delimiter so cleaning could distinguish body paragraphs from boilerplate.

For the additional corpus we used our collection runner around a pinned Supescrapper checkout. It discovered URLs from the publisher list, fetched and parsed article pages, and accepted English content using Lingua on the title and first 1,200 body characters. A discovery index and SQLite scrape ledger recorded progress. After a 90-worker attempt encountered memory and I/O problems, collection resumed at 45 workers. The 100,000 target produced a frozen export of **98,582 accepted articles**, in four batches of 20,000 and one of 18,582. A manifest records counts and hashes for exact replay. A new live crawl can retrieve different stories. [Collection guide](01_collect/README.md)

![Imported, English and clean counts; second-corpus retention; four- and five-sentence summary counts for both collections](presentation_assets/cohorts.png)

## 02 · Filter English and clean the text

The baseline language audit kept **68,236 English articles**. Cleaning decoded HTML entities, normalized Unicode and whitespace, preserved paragraph boundaries and normalized URLs for duplicate detection. It stripped publisher furniture and repeated closing paragraphs. The minimums were eight title characters, 400 body characters and two paragraphs. Story grouping preserved the connection between related records for later splitting.

| Recorded rejection reason | Baseline articles |
|---|---:|
| Duplicate story | 4,405 |
| Single paragraph | 1,466 |
| Duplicate body | 687 |
| Short title | 1 |
| Duplicate URL | 1 |
| **Total rejected after English filtering** | **6,560** |

**How we identified the 4,405 duplicate stories.** The cleaner first checked for an already accepted normalized URL or an exact match on the cleaned body hash (ignoring case and whitespace). Those rows have their own rejection reasons in the table. For the remaining rows it applied this cross-publisher rule:

1. Find previously accepted articles from a **different source domain** with the **same headline** after case folding and whitespace normalization, and the same publication-date key (the first ten characters of the stored timestamp; two missing dates share an empty key).
2. Take up to the **first 6,000 characters** of each cleaned body. Continue only if the shorter excerpt is at least **90% as long** as the longer one.
3. Compare the character sequences using Python’s `difflib.SequenceMatcher`. If its similarity ratio is **0.90 or higher**, keep the earlier accepted article and reject the incoming row as `duplicate_story`. The rejected record stores the retained article’s ID in `duplicate_of_article_id` and inherits its story group.

For example, two publishers could carry the same wire report under the same headline on the same day, with one publisher changing the closing paragraph. That pair could pass all three checks. Two reporters covering the same event with different headlines would never reach the body comparison. Thus **4,405 counts rejected rows**, rather than distinct events or duplicate pairs. [Cleaning implementation](02_clean/run/preprocess_clean.py)

The baseline handoff was **61,676 clean articles**. Cleaning the second collection retained **88,986**. Later identity checks compared article IDs, story groups, normalized URLs, body hashes, summaries and titles. They excluded 25,978 fresh rows, leaving 63,008 eligible fresh articles. Identical headlines can occur on different stories, so this conservative rule also costs coverage. [Cleaning guide](02_clean/README.md)

## 03 · Generate four- or five-sentence summaries

NVIDIA NIM received the cleaned title and body. The prompt asked for a factual summary of four or five sentences. The runner validated responses, recorded model and prompt provenance, retried throttled requests and checkpointed successful work in SQLite. The saved lightning profile specifies 20 requests per minute. Model profiles and prompt revisions varied across the historical run. Exact replay uses the stored responses. [Summarization guide](03_nvidia_summarization/README.md)

## 04 · Validate and publish the model input

Publication checked that the enriched rows matched the clean rows in order and original fields, that article IDs were unique, and that summaries had NVIDIA provenance and a valid sentence count. All **61,676** baseline articles passed: **51,404** had four sentences and **10,272** had five. The second collection published **88,986 summaries** across five batches: **84,520** had four sentences (95.0%) and **4,466** had five (5.0%). These counts use the publication sentence splitter on the cleaned articles, before the later identity screen reduced the eligible fresh pool to 63,008. The handoff is Parquet with an optional CSV export. Stage 06 and the classifier both consume the summary text. [Publication guide](04_publish_summaries/README.md)

![Recorded distributions of cleaned article body length and generated summary length](presentation_assets/summary-lengths.png)

## 05 · Explore publisher coverage and imbalance

EDA checked missing fields, duplicates, language retention, publication years, body and summary lengths, publisher counts and the mix of AI reference categories. The clean baseline covered **221 domains**. BuzzFeed News contributed 5,963 articles and the Orange County Register contributed 5,769. Publisher concentration matters because a model can learn a publisher’s style as well as the topic. The category counts later showed why overall accuracy alone could conceal weak performance on energy or world news. [EDA notebook](05_explore_data/05_explore_data.ipynb)

![Top publisher domains in the English clean baseline](presentation_assets/publisher-coverage.png)

## 06 · Embed only the summaries

### One summary becomes two rows of numbers

Stage 06 runs two encoders independently on the **same four- or five-sentence summary**. Each tokenizer turns its input into token IDs. Each transformer then gives every token a vector that reflects its surrounding words. The encoders pool those token vectors differently:

| Encoder | How it forms one vector for the whole summary | Saved output per article |
|---|---|---|
| MiniLM (`all-MiniLM-L6-v2`) | Takes the mean of the token vectors included by the attention mask. | 384 signed `float32` values |
| BGE (`bge-small-en-v1.5`) | Uses the final contextual vector of the leading classification token (`[CLS]`). | 384 signed `float32` values |

Both vectors are divided by their own Euclidean length. After this normalization, the sum of the 384 squared coordinates is approximately one. Stage 06 writes **two separate matrices of shape 61,676 × 384** for the original corpus. Each encoder has its own `embeddings.npy` and `embedding_index.csv`. Stage 07 looks up each article ID in each index before comparing or combining rows. CPU quantization speeds up the encoders’ linear layers; the saved vectors still use floating-point decimals. [Encoding implementation](06_embed_summaries/run/features.py)

### What do the decimals tell us?

For a small demonstration, we ran the local encoders on three invented one-sentence inputs. These make the arithmetic visible without publishing project articles.

- **A — football:** “The striker scored a late goal to win the cup final.”
- **B — football paraphrase:** “A last-minute goal secured the football championship.”
- **C — monetary policy:** “The central bank raised interest rates to slow inflation.”

| Encoder | First 5 of A’s 384 coordinates | Cosine similarity A to B | Cosine similarity A to C |
|---|---|---:|---:|
| MiniLM | `[-0.0134, +0.0932, -0.0681, +0.0632, +0.1681, …]` | 0.658 | -0.062 |
| BGE | `[-0.0084, +0.0758, +0.0364, +0.0043, +0.0543, …]` | 0.821 | 0.447 |

Each similarity is the dot product across **all 384 coordinates within the same encoder**: multiply corresponding coordinates, then add the products. For unit vectors this equals cosine similarity. Both encoders place the football paraphrase closer to A than the monetary-policy sentence. A single coordinate has no assigned category meaning, and a similarity of 0.8 would not mean an 80% chance of sports. MiniLM and BGE learned different coordinate systems, so comparing coordinate 1 across the two models does not measure topic agreement.

### Which vector reaches the clustering model?

Stage 07 evaluated MiniLM alone, BGE alone and both together. For the joint candidate it placed the aligned MiniLM row followed by the BGE row, producing **768 embedding values** before any additional features. The selected teacher used **384 BGE values + 20 neighborhood values = 404 inputs**. Those extra values are two sets of ten similarity-weighted category votes from the closest 6 and 48 training summaries. The model scales the votes by 0.65 before appending them. MiniLM therefore contributed to the model comparison, while the published teacher uses BGE at inference. Stage 10 reads the summary text directly and learns its own RoBERTa representation. [Feature combination](07_fit_clusters/run/category_prototypes/cues.py) · [Teacher prediction](07_fit_clusters/run/category_prototypes/predict.py)

![The same articles colored by ten categories and by six broader sections](presentation_assets/cluster-projection.png)

Both charts show the same 1,800 articles. The colors show how ten categories became six broader sections.

## 07 · How we chose ten news categories

- **MiniBatch K-means** used **256** local groups in the neighborhood model. We chose that number in advance.
- **HDBSCAN** found **86 groups** with `min_cluster_size=100` and `min_samples=10`.

### How did we get from 86 groups to ten?

The 86 groups were too specific for our news sections. We started again from the article summaries and ran **DBSCAN**. We tried several settings and kept only runs that produced exactly ten groups.

**Features.** We used only the article summary. BGE-small converted it into 384 numbers. We compared each summary with the 256 local groups, then used a Gaussian mixture model to estimate how strongly it matched 12 underlying topics. We rounded those 12 probabilities to tenths and took their square roots. These **12 values per article** were the inputs to DBSCAN.

**Settings that produced ten clusters.** We used `eps=0.40` and `min_samples=750`. A point qualified as a dense core when its neighborhood contained at least 750 articles within a Euclidean distance of 0.40. Identical feature vectors counted once per article they represented.

We used AI reference labels to name the groups after fitting. Those names matched **41.29%** of test articles. [Explore the ten clusters](07_fit_clusters/ten_cluster_visualization.ipynb)

We then trained a model using the AI reference labels. It used each summary and its closest training examples to score all ten categories. The highest score won. We selected this model because agreement rose to **80.88%**. [Ten-category model](07_fit_clusters/run/category_prototypes/predict.py)

## 08 · How we merged ten categories into six

We combined four pairs of overlapping categories and kept sports and entertainment separate. For example, both market and energy became `market_energy`. On the same 6,214 test articles, agreement rose to **83.73%** after we applied the same mapping to the model and reference labels.

Run this example from `07_fit_clusters/run/category_prototypes/` to see both labels for one article.

```python
from predict import SummaryPredictor
from taxonomy import PARENT

model = SummaryPredictor()
article = model.predict("Oil prices rose after producers cut supply.")
category = article["source_label"]  # Winner among ten categories
print(category, PARENT[category])  # energy market_energy
```

![Agreement with AI labels before and after merging categories](presentation_assets/teacher-agreement.png)

| ID | Published target | Fine category or categories | Articles |
|---:|---|---|---:|
| 0 | market_energy | Market, energy | 6,781 |
| 1 | health_other | Health, other | 26,815 |
| 2 | sports | Sports | 21,061 |
| 3 | politics_world | Politics, world | 30,615 |
| 4 | technology_science | Technology, science | 18,964 |
| 5 | entertainment | Entertainment | 13,566 |

## 09 · Split by class and story group

The original ten-class split had 49,343 training articles, including 14,505 politics articles and only 699 energy articles. In the six-class experiment we pooled **99,019 real training rows + 6,167 original validation + 6,262 fresh validation + 6,354 fresh test = 117,802**. The original test cohort of 6,166 was outside that pool. The 99,019 comprised 48,627 eligible original training articles and 50,392 fresh ones.

Seed 42 assigned whole story groups within each merged category to fresh partitions targeting 70/15/15. The resulting split had **82,463 train, 17,670 validation and 17,669 test**. Each partition contains all six categories. The six-class run used the observed training distribution and unweighted cross-entropy. Validation and test received no augmentation. [Split guide](09_split_dataset/README.md)

![Original ten-class training imbalance and final six-category counts by partition](presentation_assets/imbalance.png)

### How the category mix changed between collections

The chart counts every cleaned article with a teacher assignment in each collection, before identity screening for the later continuation and before any training-only augmentation. Within each panel, blue and orange each sum to 100% (apart from rounding). The right panel applies the fixed parent mapping to the same rows. This distinguishes a change in publisher/topic mix from the purely arithmetic effect of merging sections.

![Share of each class in each cleaned collection, using both the ten prototypes and six merged labels](presentation_assets/imbalance-by-collection.png)

| Fine category | Original count | Original share | Second count | Second share |
|---|---:|---:|---:|---:|
| politics | 18,131 | 29.4% | 20,473 | 23.0% |
| sports | 11,370 | 18.4% | 13,425 | 15.1% |
| other | 9,960 | 16.1% | 15,505 | 17.4% |
| entertainment | 7,053 | 11.4% | 10,945 | 12.3% |
| technology | 6,408 | 10.4% | 15,221 | 17.1% |
| health | 3,351 | 5.4% | 4,818 | 5.4% |
| market | 2,252 | 3.7% | 3,540 | 4.0% |
| world | 1,385 | 2.2% | 1,489 | 1.7% |
| science | 893 | 1.4% | 2,200 | 2.5% |
| energy | 873 | 1.4% | 1,370 | 1.5% |

## 10 · Train RoBERTa and evaluate the selected checkpoint

A summary is tokenized to at most 256 tokens. RoBERTa produces a vector for every token. Masked mean pooling averages the content-token vectors, excluding padding and special tokens. A dense layer reduces the pooled vector to 256 units, followed by layer normalization, GELU, dropout and a final layer with one score per category. At inference the highest softmax probability gives the predicted section.

### Which weights the model learns and which settings we chose

The trainable **parameters** are RoBERTa's token and position embeddings, attention and feed-forward weights, and the dense head's weights and biases. A summary produces one 768-value pooled vector. The head learns a 768 × 256 projection followed by a 256 × K output projection, where K is ten or six. The verified six-class checkpoint stores **124,645,632 encoder parameter values** and **198,918 head parameter values** (124,844,550 total). The head count includes both dense layers, their biases and layer-normalization scale and offset. The classifier reads content-token outputs, so the encoder’s stored pooler is unused by the classifier forward pass. **Class weights** are fixed multipliers in the loss. **Hyperparameters** such as learning rate, dropout and batch size control how the optimizer updates the trainable parameters.

| Run | Starting weights | Loss and balance | Articles per update | Warmup | Epochs completed / selected |
|---|---|---|---:|---:|---:|
| Original ten | Pretrained RoBERTa + new head | Smoothed, class-weighted cross-entropy | 1 × 32 accumulated = 32 | 10% | 5 / 3 |
| Targeted focal ten | Original epoch 3 | Focal, gamma 2; no class weights; targeted data | 32 × 1 = 32 | 10% | 3 / 2 |
| All-real ten | Original epoch 3 | Unweighted smoothed cross-entropy | 96 × 1 = 96 | 10% | 5 / 4 |
| Fresh six | Pretrained RoBERTa + new six-output head | Unweighted smoothed cross-entropy | 64 × 1 = 64 | 6% | 5 / 5 |

**Learning rates.** All four profiles use AdamW with a peak encoder rate of **0.00002** and a head rate of **0.00010**. The head gets five times the encoder rate, allowing the category decision layer to adapt faster while taking smaller steps through pretrained language weights. The schedules warm up linearly and then decay toward zero over planned optimizer updates. This is why successive progress lines show different rates. An accumulated update happens after the microbatches have contributed gradients. The resumed baseline also preserves scheduler state and adjusts remaining decay when the training horizon changes.

**Other settings.** The maximum input is 256 tokens. Layer normalization stabilizes the 256-unit hidden head, GELU introduces nonlinearity, and dropout of 0.30 randomly masks hidden activations during training. AdamW uses weight decay 0.01, first- and second-moment coefficients 0.9 and 0.999, and epsilon 1e-8 for numerical stability. Gradient norm clipping at 1.0 limits large updates. The profiles use mixed precision and seed 42. The six-class notebook selected the best validation macro-F1 with patience 2 for early stopping. Test articles supplied the final report after checkpoint selection.

### Why we switched losses, and why we switched back

**Cross-entropy.** For a hard target, the loss is `−log(p)`, where `p` is the probability of the assigned class. Smoothed cross-entropy uses a target distribution: with smoothing 0.05 it distributes 0.05 uniformly among K labels and adds 0.95 to the correct one. In the original run, each class's loss weight was proportional to the inverse square root of its training count, normalized so the ten weights averaged one. Energy had 699 training examples and weight 1.84; politics had 14,505 and weight 0.40. Mean reduction over the baseline's single-example microbatches canceled the target-class weight in the hard-target term. The smoothed term still depends on the weights. Accumulating 32 gradients did not recreate weighting across a mixed batch.

**Focal loss.** Trial 2 was intended to spend less gradient effort on easy articles and more on examples the model still confused. The standard hard-target focal term is `−(1 − p)^gamma × log(p)`. With gamma 2, a correct label at probability 0.90 gets a multiplier of 0.01; at probability 0.20 it gets 0.64. That factor follows difficulty, regardless of class. The targeted run separately altered class exposure through real minority stories and alternate training summaries. Its saved profile records gamma 2, smoothing 0.05 and no class weights. The figure illustrates the hard-target formula; the archived profile does not specify how the focal factor and smoothing were combined internally.

![Illustrative cross-entropy and focal loss curves and the saved baseline class weights](presentation_assets/loss-and-weights.png)

**Observed trade-off.** On fresh test articles, focal training recovered 92.86% of actual energy articles, but only 33.12% of its energy predictions were correct. World likewise had 85.88% recall and only 20.51% precision. This pattern is consistent with overpredicting classes whose training exposure was increased. The all-real continuation restored the full class mix and unweighted smoothed cross-entropy, bringing fresh-test accuracy back from 69.48% to 89.33%. Because both the sampled data and the loss changed, this comparison cannot assign the drop to focal loss alone.


**Trial 1 — original ten classes.** The baseline used smoothed cross-entropy with square-root inverse-frequency weights. Local training accumulated gradients over 32 single-example batches. With mean reduction a single target’s weight cancels for the hard-label term, which limits how much this configuration can rebalance gradients. Validation macro-F1 selected epoch 3. Training accuracy continued rising afterward.

**Trial 2 — targeted focal continuation.** Starting from epoch 3, we added 6,397 eligible real minority-class articles and 6,113 alternate summaries derived from training parents. Three focal-loss epochs emphasized hard examples. Energy recall on the fresh test reached 92.86%, but precision was only 33.12%. Many predicted energy stories belonged to other sections. This motivated restoring examples from every class.

**Trial 3 — all-real ten-class continuation.** We restarted from the original epoch-3 checkpoint using 99,019 real training articles, all ten classes and unweighted smoothed cross-entropy. The Colab run selected additional epoch 4. On the same fresh test cohort as trial 2, accuracy improved by 19.85 percentage points. Both the data mix and objective changed, so that gain cannot be attributed to either choice alone.

**Trial 4 — fresh six-output head.** This model started from pretrained RoBERTa-base with a new head. It used AdamW, FP16, a batch of 64, dropout 0.3 and label smoothing 0.05. Of the five epochs recorded in the supplied results archive, epoch 5 had the highest validation macro-F1 (90.18%). An eight-epoch run was reported separately; the available export supports results through epoch 5. [Training and inference guide](10_train_classifier/README.md)

| Training run | Selected epoch | Test cohort | Train accuracy | Val. accuracy | Test accuracy | Macro precision | Macro recall | Macro F1 |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| Original | 3 | Original · 6,166 | 94.36% | 90.06% | 89.49% | 86.10% | 86.11% | 86.01% |
| Targeted focal | 2 | Fresh · 6,354 | 96.51% | 89.83% | 69.48% | 63.14% | 78.77% | 61.65% |
| All-real continuation | 4 | Fresh · 6,354 | 97.44% | 90.29% | 89.33% | 85.00% | 86.32% | 85.52% |
| Six-class head | 5 | Pooled · 17,669 | 97.81% | 90.76% | 91.26% | 90.43% | 90.82% | 90.62% |

![Held-out accuracy and macro precision, recall and F1 for each training experiment](presentation_assets/test-comparison.png)

Accuracy counts all correct articles. Macro precision, recall and F1 give each section equal weight. Precision answers how often a predicted section was correct. Recall answers how many articles belonging to that section the classifier recovered. For these single-label runs, per-class accuracy measured among true members of a class equals recall.

![Per-category held-out precision, recall and F1 for each of the four runs](presentation_assets/class-metrics.png)

![Training and validation accuracy by epoch with each selected checkpoint marked](presentation_assets/training-curves.png)

The dotted line marks checkpoint selection in each run. Epochs for trials 2 and 3 count from the start of continuation. The original history has no training accuracy for epoch 1. For the six-class run, validation loss was lowest at epoch 2 (0.4442) and rose to 0.4840 at epoch 5, while train accuracy reached 97.81%. Extra epochs improved validation accuracy modestly and increased the train–validation gap.

### Class accuracy, recall and F1 across the four transformer runs

The question for each category is **how many of its articles did the model recognize?** Class accuracy and recall give the same answer here: correct predictions for that category divided by its number of articles. F1 also accounts for articles incorrectly assigned to the category. The tables report percentages at the checkpoint selected by validation macro-F1. Each support count is the number of actual validation articles in that class.

Training accuracy below is the overall value logged during the selected epoch. None of the four exports recorded training recall or training F1 by category. The three ten-class runs saved per-class validation and test reports. The six-class run saved per-class test results and overall validation results. A dash in the chart or tables means the export did not record that measurement.

![Per-class accuracy (recall) and F1 on validation and test for the four selected transformer checkpoints](presentation_assets/class-validation-by-run.png)

#### 1. Original ten-class baseline

At selected epoch 3, the log recorded **94.36% training accuracy**, **90.06% validation accuracy** and **85.47% validation macro-F1**. The training split contained 49,343 examples. The validation split contained 6,167 articles and the original test split contained 6,166.

| Category | Validation articles | Val. class acc. / recall | Val. F1 | Test class acc. / recall | Test F1 |
|---|---:|---:|---:|---:|---:|
| Energy | 87 | 78.16% | 78.61% | 79.31% | 82.63% |
| Entertainment | 705 | 88.79% | 90.53% | 88.09% | 89.22% |
| Health | 335 | 88.36% | 85.55% | 85.97% | 83.84% |
| Market | 225 | 85.78% | 82.66% | 87.11% | 83.58% |
| Other | 996 | 78.51% | 81.29% | 76.91% | 81.06% |
| Politics | 1,813 | 94.82% | 92.64% | 93.44% | 91.37% |
| Science | 89 | 78.65% | 80.00% | 79.78% | 82.08% |
| Sports | 1,137 | 97.98% | 97.68% | 97.54% | 97.37% |
| Technology | 641 | 91.26% | 93.83% | 92.51% | 92.95% |
| World | 139 | 72.66% | 71.89% | 80.43% | 76.03% |

#### 2. Targeted focal continuation

At selected epoch 2, the log recorded **96.51% training accuracy**, **89.83% validation accuracy** and **84.84% validation macro-F1**. The training split contained 61,853 examples. The validation split contained 6,167 articles and the fresh test split contained 6,354.

| Category | Validation articles | Val. class acc. / recall | Val. F1 | Test class acc. / recall | Test F1 |
|---|---:|---:|---:|---:|---:|
| Energy | 87 | 86.21% | 74.63% | 92.86% | 48.83% |
| Entertainment | 705 | 89.79% | 90.62% | 58.52% | 72.30% |
| Health | 335 | 82.69% | 84.32% | 95.25% | 60.43% |
| Market | 225 | 86.67% | 84.78% | 93.61% | 46.98% |
| Other | 996 | 78.61% | 81.39% | 31.03% | 45.27% |
| Politics | 1,813 | 93.22% | 92.40% | 72.91% | 81.95% |
| Science | 89 | 85.39% | 80.00% | 94.44% | 51.16% |
| Sports | 1,137 | 98.24% | 97.81% | 96.13% | 97.23% |
| Technology | 641 | 92.20% | 93.51% | 67.05% | 79.27% |
| World | 139 | 74.10% | 68.90% | 85.88% | 33.11% |

#### 3. All-real ten-class continuation

At selected epoch 4, the log recorded **97.44% training accuracy**, **90.29% validation accuracy** and **85.74% validation macro-F1**. The training split contained 99,019 examples. The validation split contained 6,167 articles and the fresh test split contained 6,354. The table uses original validation, which selected the checkpoint. On the separate fresh validation cohort of 6,262 articles, accuracy was 89.35% and macro-F1 was 85.76%.

| Category | Validation articles | Val. class acc. / recall | Val. F1 | Test class acc. / recall | Test F1 |
|---|---:|---:|---:|---:|---:|
| Energy | 87 | 86.21% | 80.21% | 90.18% | 81.12% |
| Entertainment | 705 | 91.35% | 90.90% | 91.90% | 88.92% |
| Health | 335 | 86.87% | 85.84% | 86.44% | 83.20% |
| Market | 225 | 86.22% | 86.80% | 81.58% | 80.22% |
| Other | 996 | 81.53% | 82.10% | 81.70% | 82.76% |
| Politics | 1,813 | 92.83% | 92.60% | 90.02% | 90.72% |
| Science | 89 | 82.02% | 81.56% | 84.85% | 86.38% |
| Sports | 1,137 | 97.98% | 97.85% | 97.93% | 98.29% |
| Technology | 641 | 92.98% | 93.42% | 91.54% | 92.81% |
| World | 139 | 61.87% | 66.15% | 67.06% | 70.81% |

#### 4. Six-class classifier

At selected epoch 5, the log recorded **97.81% training accuracy**, **90.76% validation accuracy** and **90.18% validation macro-F1**. The training split contained 82,463 examples. The validation split contained 17,670 articles and the pooled test split contained 17,669. This export covers five epochs. The class-level scores available for the selected checkpoint are in the test columns.

| Category | Validation articles | Val. class acc. / recall | Val. F1 | Test class acc. / recall | Test F1 |
|---|---:|---:|---:|---:|---:|
| Entertainment | 2,035 | — | — | 89.34% | 90.07% |
| Health / other | 4,022 | — | — | 86.92% | 86.85% |
| Market / energy | 1,017 | — | — | 86.63% | 84.47% |
| Politics / world | 4,592 | — | — | 91.46% | 91.72% |
| Sports | 3,159 | — | — | 98.23% | 98.27% |
| Technology / science | 2,845 | — | — | 92.37% | 92.32% |

On the same 6,354 fresh test articles, focal training recovered 92.86% of energy articles and scored 48.83% energy F1. The all-real continuation recovered 90.18% and scored 81.12% energy F1. The higher F1 reflects fewer false energy predictions. On the six-class test, sports reached 98.27% F1 and market / energy reached 84.47%.

The training histories, confusion matrices and exported classification reports are indexed in the [stage 10 notebook](10_train_classifier/10_train_classifier.ipynb). For trials 1–3, the validation figures in the tables come from the selected checkpoint on the same original validation cohort. Trials 2 and 3 also share a fresh test cohort. Trial 4 uses merged categories and a new split.

## What the evidence supports

Mapping the **same** all-real ten-class predictions to the six targets raised fresh-test accuracy from **89.33% to 90.57%**. That is the measured benefit of forgiving errors within merged sections. Training a six-output head produced **91.26% accuracy on a different test split**. The two scores cannot isolate the effect of retraining. The six-class test measures agreement with the teacher; independent editorial review would answer a different question.

Sports was the strongest final section (98.27% F1). Market/energy had the lowest F1 (84.47%). Health/other was involved as either prediction or target in **1,059 of 1,544 errors**, including 469 confusions with politics/world. This is the clearest remaining category boundary to review. The six-section setup cleared 90% on validation and test. It fell short of the 95% stretch target.

The settings above come from the saved baseline training configuration, the focal Colab profile, the all-real Colab results archive and the [six-class training notebook](cloud/six_class_training/six_class_training.ipynb). The [local trainer](10_train_classifier/run/train.py) provides the baseline weighting and scheduler implementation.

### What limited accuracy after training?

**Class imbalance is the strongest directly visible data issue.** The original training set contained about 21 politics articles per energy article. A headline about government energy policy could plausibly fit several sections, and the rare section offered far fewer examples of that boundary. The second collection supplied new examples but had its own category mix, as the side-by-side chart shows. Minority support, publisher shift and overlapping teacher labels are plausible contributors. The trials changed several factors together, so the records do not measure the independent causal effect of imbalance.

**After merging, noise means two different things.** HDBSCAN's 10,028 unassigned points were a property of one exploratory density fit. The frozen prototype teacher assigns every summary a fine label and the parent map gives every fine label a section, so the six-class mapping creates **zero unassigned articles**. It still inherits uncertain assignments. Against the same held-out AI references, disagreement falls from 19.12% at ten labels to 16.27% at six. This is disagreement between labeling systems, not a measured rate of editorial mistakes.

![Six-class classifier misclassifications by assigned and predicted section, with correct predictions omitted](presentation_assets/merged-errors.png)

**The remaining errors concentrate at particular boundaries.** On the six-class classifier test, 249 health/other articles were predicted as politics/world and 220 went the other way. Together these account for 469 of the 1,544 errors (30.4%). Health/other had 4,022 test examples and still participated in 1,059 errors. By comparison sports had 3,159 test examples and 98.23% recall. This shows why class counts alone cannot explain performance: the broad “other” label joins disparate topics. The final 97.81% train vs 90.76% validation accuracy also shows a generalization gap. A targeted audit would compare summaries and retained fine labels on the validation side of this boundary before changing the taxonomy again.

## Where to find and reproduce the work

Start with the [root run guide](README.md) for environment setup and the command for each numbered folder. Each stage keeps executable code and private working artifacts under `run/`. Use the [Colab notebook](cloud/six_class_training/six_class_training.ipynb) with the stage 09 ZIP for the recorded training procedure. `cloud/` also contains older experiment tooling, and `tools/` contains environment helpers. `11_evaluate_report/` is the historical evaluation folder; the active evaluation entry point is `10_train_classifier/run/evaluate.py`.

The aggregate figures draw on the local cleaning manifest, publication report, stage 05 plots, indexed BGE matrix, stage 07 held-out confusion counts, stage 09 split counts, and each selected stage 10 test report and training history. The [training notebook](10_train_classifier/10_train_classifier.ipynb) retains the reported experiments. The figures contain no article hover text.
