import streamlit as st
from groq import APIError

from shopping_agent import answer_catalog_count, build_agent

st.title("AI Shopping Agent")

if "messages" not in st.session_state:
    st.session_state.messages = []

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

if question := st.chat_input("What are you shopping for?"):
    user_message = {"role": "user", "content": question}

    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Checking the catalog..."):
            answer = answer_catalog_count(question)
            if answer is None:
                if "agent" not in st.session_state:
                    st.session_state.agent = build_agent()
                try:
                    result = st.session_state.agent.invoke(
                        {"messages": [*st.session_state.messages, user_message]}
                    )
                    answer = result["messages"][-1].text.strip()
                except APIError:
                    answer = "Groq couldn't complete the request. Please try again."
                if not answer:
                    answer = "The shopping assistant returned an empty response. Please try again."
        st.markdown(answer)

    st.session_state.messages.extend([
        user_message,
        {"role": "assistant", "content": answer},
    ])
