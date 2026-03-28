from memory_module import memory_module

memory_module.init_db()

memory_module.initialize_user("u1", "org1")
memory_module.initialize_tenant("org1")

memory_module.process_message(
    "u1",
    "org1",
    "company name is google"
)

memory = memory_module.get_memory("u1", "org1")
print(memory)