"""Satyapath entry point: sign-in gate + page registry. Navigation is drawn by the custom sidebar (ui.py), so Streamlit's own is hidden."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth

st.set_page_config(page_title="Satyapath", page_icon="🛡️", layout="wide", initial_sidebar_state="expanded")
if auth.current_user() is None:   # not signed in: the sign-in page is the only page, whatever URL was opened
    st.navigation([st.Page("login_page.py", title="Sign in", icon=":material/login:", default=True)], position="hidden").run()
else:
    pages = [st.Page("home_page.py", title="Home", icon=":material/home:", default=True),
             st.Page("1_Upload.py", title="Upload", icon=":material/upload_file:"),
             st.Page("2_Triage.py", title="Triage", icon=":material/view_list:"),
             st.Page("3_Review.py", title="Review", icon=":material/search:"),
             st.Page("4_Report.py", title="Report", icon=":material/description:"),
             st.Page("5_Entities.py", title="Entities", icon=":material/hub:"),
             st.Page("6_Timeline.py", title="Timeline", icon=":material/timeline:"),
             st.Page("7_Records.py", title="Records", icon=":material/table_view:"),
             st.Page("8_AI_Checks.py", title="AI checks", icon=":material/smart_toy:"),
             st.Page("9_Scammer_Leads.py", title="Scammer leads", icon=":material/person_search:"),
             st.Page("10_Voice_Check.py", title="Voice check", icon=":material/graphic_eq:"),
             st.Page("11_Deepfake_Check.py", title="Deepfake check", icon=":material/face:"),
             st.Page("12_Scan_Document.py", title="Scan document", icon=":material/photo_camera:"),
             st.Page("13_Assistant.py", title="Case assistant", icon=":material/forum:")]
    st.navigation(pages, position="hidden").run()
