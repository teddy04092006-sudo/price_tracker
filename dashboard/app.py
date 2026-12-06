"""Streamlit dashboard (reads everything through the REST API).  Run: streamlit run dashboard/app.py"""
import html
import os

import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
SENTIMENT_COLORS = {"Positive": "#2e9e5b", "Neutral": "#9aa0a6", "Negative": "#d93025", "Unscored": "#cfd3d7"}
SENTIMENT_VI = {"Positive": "Tích cực", "Neutral": "Trung lập", "Negative": "Tiêu cực", "Unscored": "Chưa chấm"}
REASON_VI = {"below_target": "Dưới giá mục tiêu", "sharp_drop": "Giảm sâu"}

st.set_page_config(page_title="E-commerce Price & Sentiment Tracker", page_icon="📈", layout="wide")


@st.cache_data(ttl=20, show_spinner=False)
def api_get(path: str, params: dict | None = None):
    r = httpx.get(f"{API}{path}", params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def vnd(x) -> str:
    return f"{int(x):,}".replace(",", ".") + " ₫"


# ---------------------------------------------------------------- sidebar
st.sidebar.title("📈 Price & Sentiment Tracker")
try:
    products = api_get("/products")
except httpx.HTTPError as exc:
    st.error(f"Không kết nối được API tại {API}: {exc}")
    st.stop()
if not products:
    st.warning("Chưa có sản phẩm nào. Dùng POST /products hoặc chạy `python bootstrap.py`.")
    st.stop()

product = st.sidebar.selectbox("Sản phẩm", products, format_func=lambda p: f"{p['name']} ({p['sku']})")
days = st.sidebar.slider("Khoảng thời gian (ngày)", 7, 30, 30)
pid, target = product["id"], product["target_price"]

if st.sidebar.button("🔄 Quét dữ liệu ngay", use_container_width=True):
    try:
        httpx.post(f"{API}/scan", timeout=10).raise_for_status()
        st.sidebar.success("Đã kích hoạt quét nền. Bấm 'Làm mới' sau vài giây.")
    except httpx.HTTPStatusError as exc:
        st.sidebar.warning("Đang có lượt quét chạy." if exc.response.status_code == 409 else str(exc))
if st.sidebar.button("♻️ Làm mới dữ liệu", use_container_width=True):
    st.cache_data.clear()
    st.rerun()
status = httpx.get(f"{API}/scan/status", timeout=10).json()
rep = status.get("last_report")
st.sidebar.caption("Đang quét…" if status["running"] else
                   (f"Lần quét gần nhất: {rep['finished_at'][:19]} · {rep['ok']}/{rep['targets']} OK · "
                    f"{rep['new_price_points']} mốc giá mới" if rep else "Chưa có lượt quét thủ công/định kỳ."))

# --------------------------------------------------------------- data
listings = pd.DataFrame(api_get(f"/products/{pid}/listings"))
series = api_get(f"/products/{pid}/price-history", {"days": days})
sent = api_get(f"/products/{pid}/sentiment")
kw = api_get(f"/products/{pid}/keywords", {"top_n": 12})
all_alerts = api_get("/alerts")
my_alerts = [a for a in all_alerts if a["product_id"] == pid]

st.title(product["name"])
priced = listings[listings["current_price"] > 0]  # newly added listings have no price until the first scan
pos = sent["counts"].get("Positive", 0)
k1, k2, k3, k4 = st.columns(4)
if priced.empty:
    k1.metric("Giá thấp nhất hiện tại", "–", "chưa quét")
else:
    cheapest = priced.loc[priced["current_price"].idxmin()]
    k1.metric("Giá thấp nhất hiện tại", vnd(cheapest["current_price"]),
              f"{cheapest['platform']} · {cheapest['seller_name']}", delta_color="off")
k2.metric("Giá mục tiêu", vnd(target))
k3.metric("Cảnh báo giá", len(my_alerts), f"{sum(a['is_competitor'] for a in my_alerts)} từ đối thủ", delta_color="off")
k4.metric("Đánh giá tích cực", f"{pos / sent['scored']:.0%}" if sent["scored"] else "–",
          f"{sent['total']} đánh giá", delta_color="off")

tab_price, tab_sent, tab_alert = st.tabs(["💹 Biến động giá", "💬 Cảm xúc & từ khóa", "🚨 Cảnh báo giá"])

# ------------------------------------------------------------- price tab
with tab_price:
    rows = [{"recorded_at": pd.to_datetime(p["recorded_at"]), "platform": s["platform"],
             "seller": s["seller_name"], "price": p["price"], "sold": p["sold_count"]}
            for s in series for p in s["points"]]
    if not rows:
        st.info("Chưa có lịch sử giá.")
    else:
        df = pd.DataFrame(rows)
        daily = df.groupby([pd.Grouper(key="recorded_at", freq="D"), "platform"], as_index=False)["price"].min()
        fig = px.line(daily, x="recorded_at", y="price", color="platform", markers=True,
                      title="Giá thấp nhất mỗi ngày theo sàn",
                      labels={"recorded_at": "Ngày", "price": "Giá (₫)", "platform": "Sàn"})
        fig.add_hline(y=target, line_dash="dash", line_color="#d93025", annotation_text="Giá mục tiêu")
        fig.update_layout(hovermode="x unified", legend_title_text="")
        st.plotly_chart(fig, use_container_width=True)
        with st.expander("Chi tiết từng shop"):
            df["listing"] = df["platform"] + " · " + df["seller"]
            st.plotly_chart(px.line(df, x="recorded_at", y="price", color="listing",
                                    labels={"recorded_at": "Thời điểm", "price": "Giá (₫)"}),
                            use_container_width=True)
        show = listings[["platform", "seller_name", "current_price", "original_price", "sold_count", "rating_avg"]]
        st.dataframe(show.rename(columns={"platform": "Sàn", "seller_name": "Shop", "current_price": "Giá hiện tại",
                                          "original_price": "Giá gốc", "sold_count": "Đã bán",
                                          "rating_avg": "Đánh giá TB"}),
                     use_container_width=True, hide_index=True)

# ------------------------------------------------------------- sentiment tab
with tab_sent:
    if not sent["total"]:
        st.info("Chưa có đánh giá.")
    else:
        c1, c2 = st.columns(2)
        pie = pd.DataFrame({"label": list(sent["counts"]), "n": list(sent["counts"].values())})
        pie["name"] = pie["label"].map(SENTIMENT_VI)
        c1.plotly_chart(px.pie(pie, names="name", values="n", hole=0.45, title="Tỷ lệ cảm xúc",
                               color="label", color_discrete_map=SENTIMENT_COLORS), use_container_width=True)
        bar = pd.DataFrame([{"Sàn": p, "Cảm xúc": SENTIMENT_VI[l], "label": l, "Số lượng": n}
                            for p, d in sent["by_platform"].items() for l, n in d.items()])
        c2.plotly_chart(px.bar(bar, x="Sàn", y="Số lượng", color="label", barmode="stack",
                               color_discrete_map=SENTIMENT_COLORS, title="Cảm xúc theo sàn"),
                        use_container_width=True)

        st.subheader("Từ khóa nổi bật")
        top = max([k["count"] for k in kw["praise"] + kw["complaints"]] or [1])

        def cloud(items, color):
            spans = "".join(
                f"<span style='font-size:{14 + 22 * k['count'] / top:.0f}px;color:{color};margin:4px 10px;"
                f"display:inline-block;font-weight:600'>{html.escape(k['keyword'])}"
                f"<sup style='font-size:11px;color:#888'> {k['count']}</sup></span>" for k in items)
            return spans or "<i>Không có dữ liệu</i>"

        a, b = st.columns(2)
        a.markdown("**👍 Khen nhiều nhất**", help="Cụm từ tích cực xuất hiện nhiều nhất")
        a.markdown(cloud(kw["praise"], SENTIMENT_COLORS["Positive"]), unsafe_allow_html=True)
        b.markdown("**👎 Chê nhiều nhất**")
        b.markdown(cloud(kw["complaints"], SENTIMENT_COLORS["Negative"]), unsafe_allow_html=True)
        with st.expander("Bảng tổng hợp từ khóa"):
            t1, t2 = st.columns(2)
            t1.dataframe(pd.DataFrame(kw["praise"]).rename(columns={"keyword": "Khen", "count": "Số lần"}),
                         hide_index=True, use_container_width=True)
            t2.dataframe(pd.DataFrame(kw["complaints"]).rename(columns={"keyword": "Chê", "count": "Số lần"}),
                         hide_index=True, use_container_width=True)

        st.subheader("Đánh giá gần đây")
        pick = st.selectbox("Lọc", ["Tất cả", "Negative", "Neutral", "Positive"],
                            format_func=lambda x: x if x == "Tất cả" else SENTIMENT_VI[x])
        reviews = api_get(f"/products/{pid}/reviews", {"limit": 30, **({} if pick == "Tất cả" else {"sentiment": pick})})
        if reviews:
            rdf = pd.DataFrame(reviews)[["created_at", "platform", "seller_name", "rating", "comment", "sentiment_label",
                                         "sentiment_score"]]
            rdf["sentiment_label"] = rdf["sentiment_label"].map(SENTIMENT_VI)
            st.dataframe(rdf.rename(columns={"created_at": "Thời gian", "platform": "Sàn", "seller_name": "Shop",
                                             "rating": "Sao", "comment": "Bình luận",
                                             "sentiment_label": "Cảm xúc", "sentiment_score": "Điểm"}),
                         hide_index=True, use_container_width=True)

# --------------------------------------------------------------- alert tab
with tab_alert:
    only_comp = st.toggle("Chỉ hiện đối thủ", value=False)
    shown = [a for a in all_alerts if a["is_competitor"] or not only_comp]
    st.caption(f"{len(shown)} cảnh báo trên toàn bộ sản phẩm · hàng tô đỏ = đối thủ đang bán phá giá")
    if not shown:
        st.success("Không có cảnh báo giá nào 🎉")
    else:
        adf = pd.DataFrame([{
            "Mức độ": "🔴 Nghiêm trọng" if a["severity"] == "critical" else "🟠 Cảnh báo",
            "Sản phẩm": a["product_name"], "Sàn": a["platform"], "Shop": a["seller_name"],
            "Giá hiện tại": vnd(a["current_price"]), "Giá tham chiếu (trung vị 7 ngày)": vnd(a["reference_price"]),
            "Giảm": f"{a['drop_pct']:.0%}", "Giá mục tiêu": vnd(a["target_price"]),
            "Lý do": ", ".join(REASON_VI[r] for r in a["reasons"]),
            "Đối thủ": "Có" if a["is_competitor"] else "Không", "Link": a["url"]} for a in shown])

        def red_rows(row):
            return (["background-color:#ffd6d6;color:#7a0000"] * len(row)) if row["Đối thủ"] == "Có" else [""] * len(row)

        st.dataframe(adf.style.apply(red_rows, axis=1), hide_index=True, use_container_width=True,
                     column_config={"Link": st.column_config.LinkColumn("Link")})
