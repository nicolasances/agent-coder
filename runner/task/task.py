
import os

from runner.model.task import TaskSpec
from runner.pubsub.task_queue import TaskQueue
from runner.gcp.gcp_storage import get_object

HEARTBEAT_INTERVAL_SECONDS = 300

class TaskManager: 

    def __init__(self, task_bucket_name: str, agent_name: str): 

        self.queue = TaskQueue.from_env()
        self.task_bucket_name = task_bucket_name
        self.agent_name = agent_name

    def task_object_path(self, task_id: str, filename: str) -> str:
        return f"{self.agent_name}/{task_id}/{filename}"

    def pull_task(self) -> TaskSpec:

        # Pull a task from the queue 
        task_id = self.queue.pull_task_from_queue()

        # Resolve the task
        task_json = get_object(self.task_bucket_name, self.task_object_path(task_id, "task.json"))

        return TaskSpec.from_json(task_json)        