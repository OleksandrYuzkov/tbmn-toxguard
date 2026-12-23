"""Збирає ноутбук 01_eda.ipynb з комірок нижче і виконує його."""
from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

HERE = Path(__file__).parent

cells = [
("md", """# ЛР1. Аналіз даних Jigsaw Toxic Comment Classification

Джерело: Kaggle, Jigsaw/Conversation AI, 2018. Копія: huggingface.co/datasets/thesofakillers/jigsaw-toxic-comment-classification-challenge.
Ліцензія: тексти з Wikipedia Talk, CC BY-SA 3.0. Файли лежать у `data/raw` і в git не потрапляють."""),
("code", """import re
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path.cwd().parent
RAW = ROOT / "data" / "raw"
FIG = ROOT / "reports" / "figures"
FIG.mkdir(parents=True, exist_ok=True)
LABELS = ["toxic", "severe_toxic", "obscene", "threat", "insult", "identity_hate"]
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10})
BLUE, RED, GRAY = "#2463c9", "#d64545", "#9aa5b1"

train = pd.read_csv(RAW / "train.csv")
test = pd.read_csv(RAW / "test.csv").merge(pd.read_csv(RAW / "test_labels.csv"), on="id")
print("train", train.shape, "test", test.shape)
train.head(3)"""),
("md", "## 1. Словник ознак, типи, пропуски"),
("code", """info = pd.DataFrame({"тип": train.dtypes.astype(str), "пропусків": train.isna().sum(),
                     "унікальних": train.nunique()})
print(info)
scored = (test[LABELS] != -1).all(axis=1)
print("test: оцінених рядків", scored.sum(), "з", len(test), f"({scored.mean():.1%}), решта має мітку -1")
print("порожніх текстів:", (train.comment_text.str.strip() == "").sum())"""),
("code", """for df in (train, test):
    t = df.comment_text
    df["chars"] = t.str.len()
    df["words"] = t.str.split().str.len()
    df["upper_ratio"] = t.str.count(r"[A-Z]") / t.str.count(r"[A-Za-z]").clip(lower=1)
    df["excl"] = t.str.count("!")
    df["has_ip"] = t.str.contains(r"\\b\\d{1,3}(?:\\.\\d{1,3}){3}\\b")
    df["has_url"] = t.str.contains(r"https?://|www\\.")
    df["max_repeat"] = t.str.findall(r"(.)\\1+").str.len()
train["any"] = train[LABELS].max(axis=1)
train["n_labels"] = train[LABELS].sum(axis=1)
test_s = test[scored].copy()
test_s["any"] = test_s[LABELS].max(axis=1)
train[["chars", "words", "upper_ratio", "excl"]].describe(percentiles=[.5, .9, .99]).round(2)"""),
("md", "## 2. Баланс класів"),
("code", """share = train[LABELS].mean().sort_values()
share_t = test_s[LABELS].mean().reindex(share.index)
fig, ax = plt.subplots(figsize=(8, 4))
y = np.arange(len(share))
ax.barh(y + 0.2, share * 100, 0.38, color=BLUE, label="train")
ax.barh(y - 0.2, share_t * 100, 0.38, color=GRAY, label="test (оцінені)")
for i, v in enumerate(share):
    ax.text(v * 100 + 0.2, i + 0.2, f"{v:.2%}", va="center", fontsize=9)
ax.set_yticks(y, share.index)
ax.set_xlabel("частка позитивних прикладів, %")
ax.set_title("Частка кожної мітки в train і test")
ax.legend(frameon=False)
fig.tight_layout(); fig.savefig(FIG / "eda_1_balance.png", dpi=150); plt.show()
print("будь-яка токсичність: train", f"{train['any'].mean():.2%}", "test", f"{test_s['any'].mean():.2%}")
print("співвідношення чистих до токсичних:", round((1 - train['any'].mean()) / train['any'].mean(), 1))"""),
("md", "Висновок: сильний дисбаланс. Токсичних лише близько 10 %, а threat і identity_hate менше 1 %. Accuracy тут непридатна (модель «все чисте» дає 90 %), потрібні F1, PR-AUC і зважування класів або підбір порогу."),
("code", """vc = train["n_labels"].value_counts().sort_index()
fig, ax = plt.subplots(figsize=(7, 3.6))
ax.bar(vc.index, vc.values, color=BLUE)
ax.set_yscale("log")
for x, v in vc.items():
    ax.text(x, v * 1.15, f"{v:,}".replace(",", " "), ha="center", fontsize=9)
ax.set_xlabel("кількість міток у коментаря")
ax.set_ylabel("коментарів (лог. шкала)")
ax.set_title("Скільки міток одночасно має коментар")
fig.tight_layout(); fig.savefig(FIG / "eda_2_multilabel.png", dpi=150); plt.show()
print(vc)"""),
("md", "Висновок: задача багатоміткова: 61 % токсичних коментарів (9 865 з 16 225) мають дві і більше мітки, 31 коментар має всі шість. Для платформи достатньо рішення «приховати чи ні» за ознакою any, а окремі мітки йдуть у пояснення рішення."),
("md", "## 3. Зв'язки між мітками"),
("code", """corr = train[LABELS].corr()
fig, ax = plt.subplots(figsize=(6.2, 5.2))
im = ax.imshow(corr, cmap="Blues", vmin=0, vmax=1)
ax.set_xticks(range(6), LABELS, rotation=35, ha="right"); ax.set_yticks(range(6), LABELS)
for i in range(6):
    for j in range(6):
        ax.text(j, i, f"{corr.iloc[i, j]:.2f}", ha="center", va="center", fontsize=9,
                color="white" if corr.iloc[i, j] > 0.6 else "black")
fig.colorbar(im, ax=ax, shrink=0.8, label="коефіцієнт Пірсона (phi)")
ax.set_title("Кореляція міток")
fig.tight_layout(); fig.savefig(FIG / "eda_3_corr.png", dpi=150); plt.show()
print("severe_toxic без toxic:", int(((train.severe_toxic == 1) & (train.toxic == 0)).sum()))"""),
("md", "Висновок: obscene та insult корелюють на 0,74, toxic з ними на 0,65-0,68. severe_toxic завжди має і toxic, тобто мітки ієрархічні. Модель з окремими незалежними класифікаторами втрачає цей зв'язок, тому в ЛР3 варто порівняти спільну нейромережу з шістьма виходами."),
("md", "## 4. Довжина текстів і викиди"),
("code", """fig, axes = plt.subplots(1, 2, figsize=(11, 4))
bins = np.logspace(0, np.log10(train.chars.max()), 60)
for v, c, name in ((0, BLUE, "нетоксичні"), (1, RED, "токсичні")):
    axes[0].hist(train.loc[train["any"] == v, "chars"], bins=bins, density=True, alpha=0.55, color=c, label=name)
axes[0].set_xscale("log"); axes[0].set_xlabel("довжина, символів (лог. шкала)"); axes[0].set_ylabel("щільність")
axes[0].legend(frameon=False); axes[0].set_title("Розподіл довжини")
data = [train.loc[train["any"] == v, "words"] for v in (0, 1)]
axes[1].boxplot(data, tick_labels=["нетоксичні", "токсичні"], showfliers=True, flierprops=dict(ms=2, alpha=0.3))
axes[1].set_yscale("log"); axes[1].set_ylabel("слів (лог. шкала)"); axes[1].set_title("Викиди за кількістю слів")
fig.tight_layout(); fig.savefig(FIG / "eda_4_length.png", dpi=150); plt.show()
print(train.groupby("any")[["chars", "words"]].median())
q99 = train.words.quantile(0.99)
print("99-й перцентиль слів:", q99, "| довших:", int((train.words > q99).sum()), "| максимум:", train.words.max())
print("частка коментарів до 190 слів:", round((train.words <= 190).mean(), 4))"""),
("md", "Висновок: розподіл довжини має довгий хвіст (до 1 411 слів), токсичні коментарі коротші (медіана 23 слова проти 38). Довгі тексти не видаляємо, бо це справжні дописи, але для трансформера обрізаємо до 256 токенів: це приблизно 190 слів, і повністю вміщується 93 % коментарів."),
("md", "## 5. Ознаки тексту, пов'язані з токсичністю"),
("code", """feats = {"upper_ratio > 0.5": train.upper_ratio > 0.5, "> 3 знаків оклику": train.excl > 3,
         "є IP-адреса": train.has_ip, "є URL": train.has_url, "> 20 повторів символів": train.max_repeat > 20}
rows = []
for name, mask in feats.items():
    rows.append((name, mask.mean(), train.loc[mask, "any"].mean(), train.loc[~mask, "any"].mean()))
tab = pd.DataFrame(rows, columns=["ознака", "частка коментарів", "токсичних серед них", "токсичних серед решти"])
fig, ax = plt.subplots(figsize=(8, 4))
y = np.arange(len(tab))
ax.barh(y + 0.2, tab["токсичних серед них"] * 100, 0.38, color=RED, label="коментар має ознаку")
ax.barh(y - 0.2, tab["токсичних серед решти"] * 100, 0.38, color=GRAY, label="не має")
ax.set_yticks(y, tab["ознака"]); ax.set_xlabel("частка токсичних, %")
ax.set_title("Частка токсичних залежно від простих ознак")
ax.legend(frameon=False); fig.tight_layout(); fig.savefig(FIG / "eda_5_features.png", dpi=150); plt.show()
tab.round(3)"""),
("md", "Висновок: коментарі, написані переважно великими літерами, токсичні в 60 % випадків проти 9 % для решти, з понад трьома знаками оклику в 34 %. Тому регістр не можна просто відкидати: або зберігаємо ознаку upper_ratio, або використовуємо модель, чутливу до регістру. Коментарі з IP-адресою (підписи анонімних редакторів Wikipedia) токсичні в 14 % випадків проти 10 %: модель може навчитися карати анонімність замість змісту, тому IP замінюємо нейтральним токеном. URL і довгі повтори символів, навпаки, трапляються переважно в нетоксичних текстах (технічні вставки, таблиці)."),
("md", "## 6. Дублікати і витік цілі"),
("code", """norm = lambda s: s.str.lower().str.replace(r"\\s+", " ", regex=True).str.strip()
train["norm"] = norm(train.comment_text); test_s["norm"] = norm(test_s.comment_text)
dup_in_train = train.duplicated("norm", keep=False)
conflict = train[dup_in_train].groupby("norm")["any"].nunique().gt(1).sum()
cross = train["norm"].isin(set(test_s["norm"]))
print("дублікатів усередині train:", int(dup_in_train.sum()), "| з різними мітками:", int(conflict))
print("тексти train, що є і в test:", int(cross.sum()))
ip_tox = train.loc[train.has_ip, "any"].mean(); print(f"токсичних серед коментарів з IP: {ip_tox:.1%}")
counts = pd.Series({"дублікати в train": int(dup_in_train.sum()), "конфлікт міток": int(conflict),
                    "спільні train/test": int(cross.sum())})
fig, ax = plt.subplots(figsize=(7, 3.2))
ax.bar(counts.index, counts.values, color=[BLUE, RED, GRAY])
for i, v in enumerate(counts.values):
    ax.text(i, v + max(counts.values) * 0.02, str(v), ha="center")
ax.set_ylabel("рядків"); ax.set_title("Дублікати і перетин вибірок")
fig.tight_layout(); fig.savefig(FIG / "eda_6_dups.png", dpi=150); plt.show()"""),
("md", "Висновок: після нормалізації в train 493 рядки мають дублікати, з них 13 текстів мають суперечливі мітки, а 32 тексти train трапляються і в test. Перед розбиттям дублікати видаляємо, а вибірку ділимо після нормалізації тексту, щоб однаковий коментар не потрапив і в навчання, і в перевірку. Ознак, що прямо містять мітку (ідентифікатор, порядок рядків), немає: id випадковий."),
("md", "## 7. Найчастіші слова"),
("code", """from sklearn.feature_extraction.text import CountVectorizer
cv = CountVectorizer(stop_words="english", min_df=20, token_pattern=r"(?u)\\b[a-zA-Z]{3,}\\b")
X = cv.fit_transform(train.comment_text)
vocab = np.array(cv.get_feature_names_out())
tox = np.asarray(X[train["any"].values == 1].sum(0)).ravel() + 1
cln = np.asarray(X[train["any"].values == 0].sum(0)).ravel() + 1
ratio = np.log((tox / tox.sum()) / (cln / cln.sum()))
top = np.argsort(ratio)[-15:]
fig, ax = plt.subplots(figsize=(7, 4.6))
masked = [w[0] + "*" * (len(w) - 2) + w[-1] for w in vocab[top]]
ax.barh(masked, ratio[top], color=RED)
ax.set_xlabel("log(частота в токсичних / частота в чистих)")
ax.set_title("Слова, найхарактерніші для токсичних коментарів")
fig.tight_layout(); fig.savefig(FIG / "eda_7_words.png", dpi=150); plt.show()
print("словник з min_df=20:", len(vocab))"""),
("md", "Висновок: найхарактерніші слова є лайкою, тому навіть мішок слів дасть сильний базовий результат. Але модель на словнику легко обійти (зірочки, пропуски, навмисні помилки), і вона карає згадки груп людей без образи. Тому потрібна модель на підсловах або символьних n-грамах і перевірка на хибні спрацьовування по identity-словах у ЛР4."),
("md", "## 8. Базова модель TF-IDF + логістична регресія (додаткове завдання)"),
("code", """import time
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, average_precision_score, f1_score, precision_recall_curve
from sklearn.model_selection import train_test_split

base = train.drop_duplicates("norm")
tr, va = train_test_split(base, test_size=0.1, random_state=42, stratify=base["any"])
vec = TfidfVectorizer(sublinear_tf=True, ngram_range=(1, 2), min_df=3, max_features=200_000,
                      preprocessor=lambda s: re.sub(r"\\b\\d{1,3}(?:\\.\\d{1,3}){3}\\b", " ipaddr ", s.lower()))
t0 = time.time()
Xtr = vec.fit_transform(tr.comment_text); Xva = vec.transform(va.comment_text); Xte = vec.transform(test_s.comment_text)
res = {}
for lab in LABELS + ["any"]:
    m = LogisticRegression(C=4, class_weight="balanced", max_iter=2000, solver="liblinear").fit(Xtr, tr[lab])
    pva, pte = m.predict_proba(Xva)[:, 1], m.predict_proba(Xte)[:, 1]
    p, r, th = precision_recall_curve(va[lab], pva)
    f = 2 * p * r / (p + r + 1e-12); thr = th[np.argmax(f[:-1])]
    res[lab] = dict(roc_auc=roc_auc_score(test_s[lab], pte), pr_auc=average_precision_score(test_s[lab], pte),
                    f1=f1_score(test_s[lab], pte >= thr), threshold=thr)
elapsed = time.time() - t0
metrics = pd.DataFrame(res).T.round(4)
print(metrics); print(f"час навчання 7 моделей: {elapsed:.0f} с, ознак: {Xtr.shape[1]}")
print("macro ROC-AUC по 6 мітках:", round(metrics.loc[LABELS, "roc_auc"].mean(), 4))
metrics.to_csv(ROOT / "reports" / "baseline_metrics.csv")"""),
("code", """fig, ax = plt.subplots(figsize=(6, 4.4))
m = LogisticRegression(C=4, class_weight="balanced", max_iter=2000, solver="liblinear").fit(Xtr, tr["any"])
pte = m.predict_proba(Xte)[:, 1]
p, r, _ = precision_recall_curve(test_s["any"], pte)
ax.plot(r, p, color=BLUE, lw=2, label=f"TF-IDF + LR, PR-AUC {average_precision_score(test_s['any'], pte):.3f}")
ax.axhline(test_s["any"].mean(), color=GRAY, ls="--", lw=1.2, label=f"випадковий класифікатор {test_s['any'].mean():.3f}")
ax.set_xlabel("повнота (recall)"); ax.set_ylabel("точність (precision)")
ax.set_title("PR-крива базової моделі на тесті Kaggle (ознака any)")
ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 0.08)); fig.tight_layout(); fig.savefig(FIG / "eda_8_baseline_pr.png", dpi=150); plt.show()"""),
("md", """## 9. Висновки для проєкту

1. Дисбаланс 9:1, рідкісні мітки менше 1 %: метрики F1, PR-AUC, ROC-AUC; class_weight або зважена функція втрат; поріг підбирається на валідації.
2. Мітки ієрархічні та корельовані: для платформи рішення «приховати» за any, мітки як пояснення.
3. Довгий хвіст довжин: обрізання до 256 токенів, довгі тексти не видаляються.
4. Артефакти Wikipedia (IP-адреси, підписи): замінювати токеном, інакше модель вчиться на них.
5. Дублікати: видалити до розбиття, ділити після нормалізації.
6. Валідація: офіційний test Kaggle (63 978 оцінених рядків) як відкладений; на train стратифікована 5-кратна перехресна перевірка за any з фіксованим seed 42."""),
]

nb = nbf.v4.new_notebook()
nb.cells = [nbf.v4.new_markdown_cell(s) if t == "md" else nbf.v4.new_code_cell(s) for t, s in cells]
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
NotebookClient(nb, timeout=1800, kernel_name="python3", resources={"metadata": {"path": str(HERE)}}).execute()
nbf.write(nb, HERE / "01_eda.ipynb")
print("ok")
