"""Reviews: how scores react to delivery, and what unhappy customers write (Portuguese text).

The text analysis is deliberately transparent: a theme dictionary that anyone can audit,
plus the words that most distinguish 1-2 star comments from 4-5 star ones (log-odds with
a prior). No black-box sentiment model is needed when the score is already the label.
"""
import re
import unicodedata

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import CountVectorizer

from olist import config, db

# Patterns are matched on lower-case text without accents
THEMES = {
    "Not received / late": r"nao (?:recebi|chegou|foi entregue|entregaram|veio)|ainda nao|atras|demor|fora do prazo"
                           r"|prazo (?:de entrega )?(?:nao|venc|expir|ultrapass)|aguardando|nao entreg",
    "Wrong or missing item": r"errad|trocad|diferente d|faltando|falt(?:ou|a) |incomplet|veio (?:so|apenas|somente)"
                             r"|(?:apenas|somente|so) (?:um|uma|1) |outro produto|nao era o",
    "Damaged or poor quality": r"defeit|quebrad|danific|estragad|rasgad|amassad|nao funciona|parou de funcionar"
                               r"|qualidade|pessim|ruim|falsificad|original",
    "Seller or support": r"vendedor|loja|contato|atendimento|nao respond|resposta|sac\b|e-?mail|reclama",
    "Refund or cancellation": r"devol|reembols|estorn|cancel|dinheiro de volta|ressarc",
}

# Small Portuguese stop-word list (articles, pronouns, auxiliaries) for the term analysis
STOPWORDS_PT = set("""
a o as os um uma uns umas de do da dos das no na nos nas em por para pra com sem e ou mas que se
eu meu minha me mim voce ele ela eles elas seu sua nos lhe isso isto esse essa este esta ja foi
era sao ser ter tem tinha ao aos pelo pela muito mais menos bem como quando ate so tambem
porem pois entao assim aqui la ainda nao sim estou esta estava fiz fez vou vai
""".split())


def normalise(text: str | None) -> str:
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip()


def reviews_frame() -> pd.DataFrame:
    df = db.query(f"""
        SELECT order_id, review_score, review_comment_message AS comment, is_late, days_vs_promise,
               main_category, customer_state
        FROM order_facts
        WHERE review_score IS NOT NULL AND NOT has_dq_issue
          AND purchase_month BETWEEN DATE '{config.ANALYSIS_START}' AND DATE '{config.ANALYSIS_END}'
    """)
    df["text"] = df["comment"].map(normalise)
    df["sentiment"] = pd.cut(df["review_score"], [0, 2, 3, 5], labels=["negative", "neutral", "positive"])
    return df


def tag_themes(df: pd.DataFrame) -> pd.DataFrame:
    """Add one boolean column per theme (a comment can have several)."""
    out = df.copy()
    for theme, pattern in THEMES.items():
        out[theme] = out["text"].str.contains(pattern, regex=True)
    return out


def theme_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Share of negative comments that mention each theme, and how late those orders were."""
    neg = tag_themes(df[(df["sentiment"] == "negative") & (df["text"] != "")])
    rows = []
    for theme in THEMES:
        hit = neg[neg[theme]]
        rows.append({"theme": theme, "comments": len(hit), "share_of_negative_comments": len(hit) / len(neg),
                     "late_rate": hit["is_late"].astype(float).mean()})
    any_theme = neg[list(THEMES)].any(axis=1).mean()
    return pd.DataFrame(rows).sort_values("comments", ascending=False).assign(coverage_any_theme=any_theme)


def distinctive_terms(df: pd.DataFrame, top: int = 15) -> pd.DataFrame:
    """Words and 2-word phrases most typical of negative vs positive comments.

    Weighted log-odds with an informative Dirichlet prior (Monroe et al., 2008): it
    doesn't over-reward rare words the way a plain frequency ratio does.
    """
    texts = df[(df["text"] != "") & df["sentiment"].isin(["negative", "positive"])]
    vec = CountVectorizer(ngram_range=(1, 2), min_df=20, stop_words=list(STOPWORDS_PT),
                          token_pattern=r"(?u)\b[a-z]{3,}\b")
    X = vec.fit_transform(texts["text"])
    terms = np.array(vec.get_feature_names_out())
    neg = np.asarray(X[(texts["sentiment"] == "negative").to_numpy()].sum(axis=0)).ravel()
    pos = np.asarray(X[(texts["sentiment"] == "positive").to_numpy()].sum(axis=0)).ravel()
    prior = (neg + pos) * 0.01 + 0.01          # small informative prior
    a0 = prior.sum()
    n_neg, n_pos = neg.sum(), pos.sum()
    delta = (np.log((neg + prior) / (n_neg + a0 - neg - prior))
             - np.log((pos + prior) / (n_pos + a0 - pos - prior)))
    var = 1 / (neg + prior) + 1 / (pos + prior)
    z = delta / np.sqrt(var)
    order = np.argsort(z)
    pick = lambda idx, side: pd.DataFrame({"term": terms[idx], "z": z[idx], "side": side,
                                           "neg_count": neg[idx], "pos_count": pos[idx]})
    return pd.concat([pick(order[::-1][:top], "negative"), pick(order[:top], "positive")], ignore_index=True)


# Display form (accents restored) and English meaning of the phrases the ranking surfaces. Only the wording
# is mine; which phrases appear, and how often, comes from the data.
PHRASE_GLOSS = {
    "nao recebi": ("não recebi", "I didn't receive"), "recebi o produto": ("recebi o produto", "received the product"),
    "nao chegou": ("não chegou", "it hasn't arrived"), "nao foi entregue": ("não foi entregue", "it wasn't delivered"),
    "recebi meu produto": ("recebi meu produto", "received my product"), "nao recomendo": ("não recomendo", "I don't recommend it"),
    "gostaria de saber": ("gostaria de saber", "I'd like to know"), "nao posso": ("não posso", "I can't"),
    "nao sei": ("não sei", "I don't know"), "comprei o produto": ("comprei o produto", "I bought the product"),
    "atraso na entrega": ("atraso na entrega", "late delivery"), "nao consigo": ("não consigo", "I can't manage to"),
    "nao tenho": ("não tenho", "I don't have"), "dinheiro de volta": ("dinheiro de volta", "my money back"),
    "prazo de entrega": ("prazo de entrega", "delivery deadline"), "receber o produto": ("receber o produto", "to receive the product"),
    "demora na entrega": ("demora na entrega", "slow delivery"), "falta de respeito": ("falta de respeito", "lack of respect"),
    "passou do prazo": ("passou do prazo", "the deadline passed"), "entrei em contato": ("entrei em contato", "I got in touch"),
    "antes do prazo": ("antes do prazo", "before the deadline"), "chegou antes": ("chegou antes", "it arrived early"),
    "produto chegou": ("produto chegou", "the product arrived"), "otimo produto": ("ótimo produto", "great product"),
    "dentro do prazo": ("dentro do prazo", "within the deadline"), "produto entregue": ("produto entregue", "product delivered"),
    "entrega rapida": ("entrega rápida", "fast delivery"), "super recomendo": ("super recomendo", "highly recommend"),
    "entregue antes": ("entregue antes", "delivered early"), "otima qualidade": ("ótima qualidade", "great quality"),
    "entrega antes": ("entrega antes", "delivery ahead of time"), "tudo certo": ("tudo certo", "all good"),
    "entrega super": ("entrega super", "super delivery"), "antes da data": ("antes da data", "before the date"),
    "produto muito bom": ("produto muito bom", "very good product"), "chegou bem antes": ("chegou bem antes", "it arrived well ahead"),
    "super rapida": ("super rápida", "super fast"), "boa qualidade": ("boa qualidade", "good quality"),
    "antes do previsto": ("antes do previsto", "earlier than expected"),
}


def delivery_phrases(df: pd.DataFrame, top: int = 10) -> pd.DataFrame:
    """The phrases customers use most distinctively when an order arrives late vs. on time with 5 stars.

    2- and 3-word phrases, counted once per comment, ranked with the same weighted log-odds as
    distinctive_terms. Negations stay ("não recebi" is the point); phrases that start or end on a
    filler word, greetings and bare dates are skipped, and a phrase inside an already-picked one is not
    picked again.
    """
    t = df[df["text"] != ""]
    late = t["is_late"].fillna(False).astype(bool)
    on_time_5 = (~t["is_late"].fillna(True).astype(bool)) & (t["review_score"] == 5)
    keep_rows = (late | on_time_5).to_numpy()
    both = t[keep_rows]
    is_late = late.to_numpy()[keep_rows]
    vec = CountVectorizer(ngram_range=(2, 3), min_df=15, binary=True, token_pattern=r"(?u)\b[a-z0-9]+\b")
    X = vec.fit_transform(both["text"])
    terms = np.array(vec.get_feature_names_out())
    filler = (STOPWORDS_PT | {"o", "a", "e"}) - {"nao", "antes"}
    skip = re.compile(r"^(dia \d+|bom dia|boa tarde|boa noite)$")
    ok = np.array([w.split()[0] not in filler and w.split()[-1] not in (filler | {"nao"}) and not skip.match(w)
                   for w in terms])
    L = np.asarray(X[is_late].sum(axis=0)).ravel()
    G = np.asarray(X[~is_late].sum(axis=0)).ravel()
    prior = (L + G) * 0.01 + 0.01
    a0 = prior.sum()
    delta = (np.log((L + prior) / (L.sum() + a0 - L - prior)) - np.log((G + prior) / (G.sum() + a0 - G - prior)))
    z = np.where(ok, delta / np.sqrt(1 / (L + prior) + 1 / (G + prior)), 0.0)
    rows = []
    for side, order, counts, n in [("late", np.argsort(z)[::-1], L, int(is_late.sum())),
                                   ("on_time_5", np.argsort(z), G, int((~is_late).sum()))]:
        picked, picked_ix = [], []
        rows_side = X[is_late] if side == "late" else X[~is_late]
        for i in order:
            if len(picked) == top or (z[i] <= 0 if side == "late" else z[i] >= 0):
                break
            p = terms[i]
            if any(p in q or q in p for q in picked):
                continue
            # skip a phrase that mostly appears inside comments already counted for a picked one
            # ("recebi o produto" is nearly always "não recebi o produto")
            col = rows_side[:, i]
            if any(col.multiply(rows_side[:, j]).sum() > 0.6 * col.sum() for j in picked_ix):
                continue
            picked.append(p)
            picked_ix.append(i)
            shown, en = PHRASE_GLOSS.get(p, (p, None))
            rows.append({"side": side, "phrase": shown, "en": en, "comments": int(counts[i]),
                         "share": counts[i] / n, "group_comments": n})
    return pd.DataFrame(rows)


def score_by_delay() -> pd.DataFrame:
    """Average score by days early/late: the shape of the satisfaction curve."""
    return db.query(f"""
        SELECT greatest(least(days_vs_promise, 15), -30) AS days_vs_promise,
               count(*) AS orders, avg(review_score) AS avg_review,
               avg((review_score <= 2)::INT) AS bad_review_rate
        FROM order_facts
        WHERE is_delivered AND NOT has_dq_issue AND review_score IS NOT NULL
          AND purchase_month BETWEEN DATE '{config.ANALYSIS_START}' AND DATE '{config.ANALYSIS_END}'
        GROUP BY 1 ORDER BY 1
    """)
