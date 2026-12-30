# The recipe for the "box": Python + the libraries + our code.

FROM python:3.14-slim

WORKDIR /app

# Libraries first: Docker reuses this step when only the code changes, so rebuilding is fast.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./

# Run as a normal user, not as the all-powerful "root" user.
RUN useradd --create-home appuser
USER appuser

# Keys are NOT stored in the box. They are given when it is started.
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
