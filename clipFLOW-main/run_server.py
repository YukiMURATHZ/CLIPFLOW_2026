import clipflow.app
import uvicorn

uvicorn.run(clipflow.app.app, host='127.0.0.1', port=8770, log_level='debug')