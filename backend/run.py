"""启动 API。训练任务跑在进程内，因此默认关闭热重载，避免改档时把训练线程杀掉。"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
