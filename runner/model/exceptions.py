
class AgentRunException(Exception): 

    def __init__(self, error_code: str): 
        super().__init__()
        self.error_code = error_code