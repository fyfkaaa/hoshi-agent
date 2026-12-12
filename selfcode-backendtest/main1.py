import asyncio
import subprocess

from agents.tool import function_tool
from openai import AsyncOpenAI
from agents import Agent, Runner, run_demo_loop
from agents import set_default_openai_client, set_default_openai_api, set_tracing_disabled

@function_tool
def neofetch() -> str:
    """returns a fastfetch of system"""
    return subprocess.run("neofetch", shell=True, check=False, capture_output=True, text=True).stdout.strip()

class HoshiCLI():
    async def run(self) -> None:
        await run_demo_loop(self.hoshiAgent)
    def __init__(self):
        self.client = AsyncOpenAI(base_url="https://triklz27.ru/v1", api_key="sk-cvc-7ba80909a6ba8b707e6eaf027e7d259d3f699aface7601050edc801df16ffc92")
        set_default_openai_client(self.client)
        set_default_openai_api("chat_completions")
        set_tracing_disabled(True)

        self.hoshiAgent = Agent(
            name="Hoshi",
            instructions="answer on russian, shortly and lowercase",
            model="minimax-m4",
            tools=[neofetch]
        )

if __name__ == "__main__":
    app = HoshiCLI()
    asyncio.run(app.run())
