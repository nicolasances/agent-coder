
import os

from runner.gcp.gcp_storage import get_object
from runner.model.task import TaskSpec

class TaskSpecParsingError(Exception): 
    """Error parsing the task spec"""

class TaskDataStorage: 

    def __init__(self, agent_name: str, task_id: str): 
        self.agent_name = agent_name
        self.task_id = task_id

        self.agent_data_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"
        self.trace_filepath = f"{self.agent_name}/{self.task_id}/trace.json"
        self.task_filepath = f"{self.agent_name}/{self.task_id}/task.json"

    def get_task(self) -> TaskSpec:

        try: 
            # Resolve the task
            task_json = get_object(self.agent_data_bucket_name, self.task_filepath)

            return TaskSpec.from_json(task_json)         

        except ValueError as e: 
            print(e, flush=True)
            raise TaskSpecParsingError()
