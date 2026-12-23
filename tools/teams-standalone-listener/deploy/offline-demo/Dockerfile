# The offline runner as a container that stays beside a mockpack server. Build from the repository's root:
#   docker build -f tools/teams-standalone-listener/deploy/offline-demo/Dockerfile -t teams-offline-demo .
#   docker run -d --restart unless-stopped teams-offline-demo --mock http://<mock>/msgraph-teams --repeat
FROM python:3.12-slim
WORKDIR /repo/tools/teams-standalone-listener
COPY tools/teams-standalone-listener/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt jinja2 && useradd --uid 1000 demo
COPY tools/teams-standalone-listener .
COPY content/chapter-10-microsoft-teams/01-setup-and-requirements/microsoft-teams-forms-1.0.0.json \
     /repo/content/chapter-10-microsoft-teams/01-setup-and-requirements/
USER demo
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "tools/offline_demo.py"]
