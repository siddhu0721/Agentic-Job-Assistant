from discovery_tool import create_discovery_tool


discovery_tool = create_discovery_tool(
    "data/demo_profile.json"
)

result = discovery_tool.invoke({
    "role_keywords": [
        "AI Engineer",
        "AI Intern",
        "Machine Learning",
        "ML Engineer",
        "AI Research"
    ],
    "excluded_title_keywords": [
        "senior",
        "staff",
        "principal",
        "manager"
    ],
    "employment_types": ["Internship"],
    "work_modes": ["Remote"],
    "max_results": 5
})

print(result)