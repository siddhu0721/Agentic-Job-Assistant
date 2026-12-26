from llm import model
from schemas import JobDescription

structured_model = model.with_structured_output(
    JobDescription,
    method="json_schema",
    include_raw=True
)

jd = """
Looking for an enthusiastic Python developer. Interested candidates can contact us.
"""

response = structured_model.invoke(jd)

print(response["raw"])
print("--------next-------")
print(response["parsed"].model_dump_json(indent=4))
print("------next------")
print(response["parsing_error"])