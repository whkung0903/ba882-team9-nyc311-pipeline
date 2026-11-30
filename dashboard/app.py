"""NYC 311 Monitoring dashboard.

Run from the repo root (Cloud Shell: then Web Preview on port 8501):

    pip install -r dashboard/requirements.txt
    ML_DATASET=dev_parthvi_ml streamlit run dashboard/app.py --server.port 8501

Add more pages to the list below.
"""
import streamlit as st

st.set_page_config(page_title="NYC 311 Monitoring", layout="wide")

pages = [
    st.Page("pages/warnings.py", title="Warnings", icon=":material/warning:", default=True),
]
st.navigation(pages).run()
