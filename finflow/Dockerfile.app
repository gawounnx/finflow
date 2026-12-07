FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_DISABLE_PIP_VERSION_CHECK=1

COPY requirements.txt .

# 앱은 PyTorch를 쓰지 않는다. 질문 임베딩은 src/static_embedding.py가 numpy로 계산한다.
RUN pip install --no-cache-dir \
    -r requirements.txt

# 검색 임베딩 모델(약 16 MB)을 빌드할 때 받아 둔다. 새 인스턴스의 첫 질문에서
# Hugging Face로부터 내려받느라 기다리지 않게 하고, 실행 중에는 네트워크로 확인하지 않는다.
ENV HF_HOME=/app/.cache/huggingface
COPY src/__init__.py src/static_embedding.py ./src/
RUN python -c "from src.static_embedding import download_model; \
print(download_model('kekeappa/kor-static-embedding-128'))"
ENV HF_HUB_OFFLINE=1

COPY app_ui.py .
COPY src ./src
COPY scripts ./scripts
COPY utils ./utils
COPY styles ./styles
# 테마(색·서체·모서리). 비밀값(secrets.toml)은 .dockerignore로 제외한다.
COPY .streamlit/config.toml ./.streamlit/config.toml
COPY data/chroma ./data/chroma
# 기준금리 결정 카드. scripts/rate_decisions/build.py가 만든 파일을 읽기만 한다.
COPY data/rate_decisions/cards.json ./data/rate_decisions/cards.json

CMD ["streamlit", "run", "app_ui.py", \
     "--server.port=8080", \
     "--server.address=0.0.0.0", \
     "--server.headless=true"]