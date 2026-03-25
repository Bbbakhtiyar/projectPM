from flask import Flask
from app import config
from app.models import database
from app.routes import auth, main, api_tickets, api_presence, api_analytics, api_admin
from app.workers import auto_assign
import threading

def create_app():
    import os
    template_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
    static_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static')
    app = Flask(__name__, 
                template_folder=template_dir,
                static_folder=static_dir)
    app.config['SECRET_KEY'] = config.Config.SECRET_KEY
    

    database.init_db()
    

    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(api_tickets.bp)
    app.register_blueprint(api_presence.bp)
    app.register_blueprint(api_analytics.bp)
    app.register_blueprint(api_admin.bp)
    

    t = threading.Thread(target=auto_assign.start_worker, daemon=True)
    t.start()
    
    return app
