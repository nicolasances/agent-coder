
import os


class TaskDataStorage: 

    def __init__(self, agent_name: str, task_id: str): 
        self.agent_name = agent_name
        self.task_id = task_id
        self.agent_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"
        self.trace_filepath = f"{self.agent_name}/{self.task_id}/trace.json"
