import re
from pathlib import Path
import faiss
import streamlit as st
from sentence_transformers import SentenceTransformer
from documents import extract_text

@st.cache_resource(show_spinner="Loading medical knowledge...")
def index():
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    chunks = []
    for f in Path("knowledge").glob("*"):
        for part in re.split(r"\n\s*\n|\n(?=[A-Z])", extract_text(f.name, f.read_bytes())):
            chunks += [part[i:i+800].strip() for i in range(0, len(part), 800) if part[i:i+800].strip()]
    vectors = model.encode(chunks, normalize_embeddings=True)
    idx = faiss.IndexFlatIP(vectors.shape[1])
    idx.add(vectors)
    return model, idx, chunks

def retrieve(query):
    model, idx, chunks = index()
    scores, ids = idx.search(model.encode([query], normalize_embeddings=True), 1)
    return chunks[ids[0][0]] if scores[0][0] > 0.35 else ""
