from pathlib import Path

import streamlit as st

from rag import LocalRetriever, answer_question

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "data" / "index.json"

st.set_page_config(page_title="OCC Handbook Assistant", page_icon="OCC")
st.title("OCC Comptroller's Handbook Assistant")
st.caption("Local retrieval over downloaded OCC publications. Verify every answer against the cited source.")

if not INDEX.exists():
    st.error("Index not found. Run the setup commands in README.md first.")
    st.stop()

retriever = LocalRetriever(INDEX)
question = st.text_area("Ask a banking policy question", placeholder="What should an examiner consider for agricultural lending?")
if st.button("Search handbook", type="primary") and question.strip():
    result = answer_question(question, retriever)
    st.metric("Retrieval confidence", result["confidence"])
    st.subheader("Answer")
    st.write(result["answer"])
    st.subheader("Sources")
    for citation in result["citations"]:
        st.write(f"{citation['source']} - page {citation['page']} - score {citation['score']}")