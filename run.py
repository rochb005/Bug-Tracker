from app import create_app

app = create_app()

if __name__ == "__main__":
    # Development server only. Use a WSGI server such as gunicorn in production.
    app.run(debug=False, port=5000)
