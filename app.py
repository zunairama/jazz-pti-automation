"""Application entry point. Run: python app.py"""
from flask import Flask
from routes.pti_routes import register_routes


def create_app(config=None):
    app=Flask(__name__)
    app.config.from_mapping(MAX_CONTENT_LENGTH=60*1024*1024)
    if config:app.config.update(config)
    register_routes(app)
    return app


app=create_app()

if __name__=='__main__':
    app.run(host='127.0.0.1',port=8088,debug=False)
