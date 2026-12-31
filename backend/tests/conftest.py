import os

# Never start the background session runner (or touch a real database) during tests.
os.environ["SESSION_RUNNER_ENABLED"] = "0"
os.environ["DATABASE_PROVIDER"] = "local"
os.environ["LOCAL_DATABASE_URL"] = "postgresql+psycopg://invalid@127.0.0.1:1/gammahive_tests"
