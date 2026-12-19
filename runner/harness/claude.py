

import json

from runner.model.agent_event import KIND_TEXT, KIND_THINKING, KIND_TOOL_CALL, KIND_TOOL_RESULT

from .harness import Harness


DEFAULT_MODEL = "sonnet"


class Claude(Harness): 

    name = "claude-code"

    def resolved_model(self) -> str:
        return self.model or DEFAULT_MODEL
    
    def get_secrets_names(self) -> list[str]: 
        return [
            "claude-token", # The name of the secret in GCP Secret Manager that contains the Claude Code OAuth token.
        ]

    def get_llm_message(self, stdout_line: str) -> str:
        structured_output = self._parse_line(stdout_line)

        if structured_output.get("type") != "assistant":
            return ""

        content = self._content_blocks(structured_output)

        # A single assistant event can carry several content blocks (e.g. a
        # thinking block followed by one or more tool calls) — render all of
        # them, not just the first, or most of a real run goes silent.
        lines = []

        for block in content:
            block_type = block.get("type")

            if block_type in ["thinking", "text"]:
                text = block.get(block_type)
                if text:
                    lines.append(text)
            elif block_type == "tool_use":
                lines.append(f"[tool] {block.get('name', 'tool')}({block.get('input', {})})")

        return "\n".join(lines)

    def to_events(self, stdout_line: str) -> list[dict]:
        """Map one line of Claude Code's stream-json output to agent events (F01 §4.4): one event per
        content block. Lines that are not assistant or tool result messages give none."""

        structured_output = self._parse_line(stdout_line)
        line_type = structured_output.get("type")

        if line_type == "assistant":
            return [event for event in (self._assistant_event(block) for block in self._content_blocks(structured_output)) if event]

        if line_type == "user":
            return [self._tool_result_event(block) for block in self._content_blocks(structured_output) if block.get("type") == "tool_result"]

        return []

    def usage(self, stdout_line: str) -> dict | None:
        """What the run cost, from the final result line: token usage and cost, as reported."""

        structured_output = self._parse_line(stdout_line)

        if structured_output.get("type") != "result" or not isinstance(structured_output.get("usage"), dict):
            return None

        usage = dict(structured_output["usage"])

        if "total_cost_usd" in structured_output:
            usage["total_cost_usd"] = structured_output["total_cost_usd"]

        return usage

    @staticmethod
    def _parse_line(stdout_line: str) -> dict:
        """The line as a JSON object, or {} when it isn't one.

        The line is usually json, but not guaranteed — a stray warning or a
        line truncated by process exit shouldn't take the whole run down.
        """

        try:
            structured_output = json.loads(stdout_line)
        except json.JSONDecodeError:
            return {}

        return structured_output if isinstance(structured_output, dict) else {}

    @staticmethod
    def _content_blocks(structured_output: dict) -> list[dict]:
        message = structured_output.get("message")
        content = message.get("content") if isinstance(message, dict) else None

        return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []

    @staticmethod
    def _assistant_event(block: dict) -> dict | None:
        block_type = block.get("type")

        if block_type == "thinking" and block.get("thinking"):
            return {"kind": KIND_THINKING, "text": block["thinking"]}

        if block_type == "text" and block.get("text"):
            return {"kind": KIND_TEXT, "text": block["text"]}

        if block_type == "tool_use":
            return {"kind": KIND_TOOL_CALL, "toolCallId": block.get("id", ""), "name": block.get("name", "tool"), "input": block.get("input") or {}}

        return None

    @staticmethod
    def _tool_result_event(block: dict) -> dict:
        content = block.get("content")

        # Content is either text, or a list of blocks of which only the text ones can be shown
        if isinstance(content, list):
            content = "\n".join(item.get("text", "") for item in content if isinstance(item, dict) and item.get("type") == "text")

        return {"kind": KIND_TOOL_RESULT, "toolCallId": block.get("tool_use_id", ""), "isError": bool(block.get("is_error", False)), "content": content if isinstance(content, str) else ""}

    def build_env(self, secrets: dict) -> dict:
        # Build the environment variables needed to run the harness command.
        env = {
            "CLAUDE_CODE_OAUTH_TOKEN": secrets.get("claude-token", ""),
        }

        return env  
    
    def build_command(self, prompt: str, model: str | None, permission_mode: str = "auto"): 

        chosen_model = model if model else DEFAULT_MODEL
        
        cmd = [
            "claude", 
            "-p", 
            prompt, 
            "--model", chosen_model,
            "--output-format", "stream-json",
            "--verbose",
            "--permission-mode", permission_mode
        ]
        
        return cmd

