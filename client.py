import os,sys
url,prompt=sys.argv[2:]
if sys.argv[1]=='deep':
 from deepagents import create_deep_agent
 from deepagents.backends.filesystem import FilesystemBackend
 from langchain_openai import ChatOpenAI
 m=ChatOpenAI(base_url=url,api_key='local',model='gpt-4o',max_retries=0)
 app=create_deep_agent(model=m,backend=FilesystemBackend(root_dir=os.getcwd(),virtual_mode=True))
 print(app.invoke({'messages':[('user',prompt)]})['messages'][-1].content)
else:
 from openhands.sdk import LLM,Agent,Conversation,Tool
 from openhands.tools.grep import GrepTool
 llm=LLM(model='openai/gpt-4o',api_key='local',base_url=url,num_retries=0)
 c=Conversation(agent=Agent(llm=llm,tools=[Tool(name=GrepTool.name)]),workspace=os.getcwd(),max_iteration_per_run=4)
 c.send_message(prompt)
 c.run()
 print(c.state.execution_status)
