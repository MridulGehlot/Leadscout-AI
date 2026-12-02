"""
Agent 12: Sales Dashboard

Not a pipeline node - this is a standalone query agent the business owner
talks to directly, e.g. "Which clinics have the highest opportunity?" or
"Which industry replies most often?"

Uses LangChain's SQL utilities properly:
  - SQLDatabase wraps the MySQL connection (via SQLAlchemy)
  - create_sql_query_chain turns natural language -> SQL
  - The query is executed, then a second LLM call turns raw rows back into
    a natural-language answer

Note: state_json is a LONGTEXT column holding the full LeadState per lead.
For questions that need fields buried in there (e.g. "average pain points
per industry"), MySQL's JSON_EXTRACT / JSON_TABLE functions are the way to
query it in SQL - the prompt below tells the model that column exists so it
can use JSON_EXTRACT when needed.
"""

import sqlite3
from pathlib import Path

from langchain_community.utilities import SQLDatabase
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from config import get_llm, DB_PATH
from database import get_db_path


def get_sql_database() -> SQLDatabase:
    # Currently pointed at SQLite (temporary). To switch to MySQL later,
    # replace this URI with:
    #   f"mysql+mysqlconnector://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}"
    uri = f"sqlite:///{get_db_path(DB_PATH)}"
    # include_tables restricts the agent to the leads table only - avoids it
    # wandering into other tables that might exist in the same database.
    return SQLDatabase.from_uri(uri, include_tables=["leads"])


# Hand-written NL -> SQL chain, built with plain LCEL instead of the
# create_sql_query_chain helper (that helper moved/changed across LangChain
# 1.x reorganizations - writing it directly avoids depending on wherever it
# currently lives, and is clearer about what's actually happening: we give
# the model the table schema, it writes SQL, we strip any markdown fencing).
SQL_GEN_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You write SQLite queries. Given a table schema and a question, write "
     "ONE SQLite SELECT query that answers it. Output ONLY the raw SQL - no "
     "markdown fences, no explanation, no trailing semicolon commentary."),
    ("human", "Schema:\n{schema}\n\nQuestion: {question}\n\nSQL query:")
])


def _clean_sql(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.replace("sql\n", "", 1).replace("sqlite\n", "", 1)
    return text.strip().rstrip(";")


def execute_read_only_sql(query: str, max_rows: int = 500) -> str:
    """Run a bounded, read-only query against the leads table only."""
    statement = query.strip()
    if len(statement) > 4000 or not statement:
        raise ValueError("The generated SQL query is empty or too long.")
    if statement.split(None, 1)[0].upper() not in {"SELECT", "WITH"}:
        raise ValueError("Only read-only SELECT queries are allowed.")

    def authorize(action, arg1, arg2, *context):
        if len(context) != 2:
            return sqlite3.SQLITE_DENY
        if action in {
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_RECURSIVE,
        }:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and arg1 == "leads":
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() != "load_extension":
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    uri = f"{Path(get_db_path(DB_PATH)).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.set_authorizer(authorize)
        conn.set_progress_handler(lambda: 1, 20000)
        cursor = conn.execute(statement)
        rows = [dict(row) for row in cursor.fetchmany(max_rows + 1)]
        truncated = len(rows) > max_rows
        if truncated:
            rows = rows[:max_rows]
        result = repr(rows)
        if truncated:
            result += f"\nResult truncated to {max_rows} rows."
        return result[:12000]
    finally:
        conn.close()


# Turns the raw SQL result back into a plain-English answer.
ANSWER_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a sales assistant answering a business owner's question about "
     "their leads. You are given the SQL query that was run and its raw "
     "result. Answer in plain, direct language - a sentence or short list, "
     "not a data dump. If the result is empty, say so plainly rather than "
     "guessing."),
    ("human",
     "Question: {question}\n\nSQL used: {query}\n\nRaw result: {result}")
])


def ask_dashboard(question: str) -> str:
    """Entry point: ask a natural-language question about the CRM data."""
    db = get_sql_database()
    llm = get_llm(temperature=0)

    # 1. Natural language -> SQL
    sql_chain = SQL_GEN_PROMPT | llm | StrOutputParser()
    raw_sql = sql_chain.invoke({"schema": db.get_table_info(), "question": question})
    sql_query = _clean_sql(raw_sql)

    # 2. Execute SQL
    raw_result = execute_read_only_sql(sql_query)

    # 3. Raw result -> natural language answer
    answer_chain = ANSWER_PROMPT | llm | StrOutputParser()
    answer = answer_chain.invoke({
        "question": question,
        "query": sql_query,
        "result": raw_result,
    })

    return answer


if __name__ == "__main__":
    # Quick manual test, e.g.:
    #   python agents/dashboard_agent.py
    import sys
    q = " ".join(sys.argv[1:]) or "Which leads have the highest score?"
    print(ask_dashboard(q))