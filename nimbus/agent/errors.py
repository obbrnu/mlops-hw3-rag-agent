class AgentError(Exception): pass

class LLMStreamError(AgentError): pass

class EmbeddingError(AgentError): pass