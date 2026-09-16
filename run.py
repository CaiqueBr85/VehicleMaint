import logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    force=True
)
logging.getLogger("apscheduler").setLevel(logging.DEBUG)

from app import create_app, db
from dotenv import load_dotenv
load_dotenv()
app = create_app()

if __name__ == "__main__":
    with app.app_context():
        db.create_all()

    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)