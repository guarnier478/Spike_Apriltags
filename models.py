class VariableInfo:
    """
    Data model representing a single configurable variable parsed from Python files.
    """
    def __init__(self, name, value_str, metadata, filepath, start_line, end_line):
        self.name = name
        self.value_str = value_str
        self.metadata = metadata or {}
        self.filepath = filepath
        self.start_line = start_line
        self.end_line = end_line

    @property
    def label(self):
        return self.metadata.get('label', self.name)

    @property
    def group(self):
        return self.metadata.get('group', 'Experimento')

    @property
    def type(self):
        return self.metadata.get('type', 'text')

    @property
    def options(self):
        return self.metadata.get('options', '')

    @property
    def unit(self):
        return self.metadata.get('unit', '')

    @property
    def min(self):
        return self.metadata.get('min', '')

    @property
    def max(self):
        return self.metadata.get('max', '')

    @property
    def sync(self):
        return self.metadata.get('sync', '')

    @property
    def description(self):
        return self.metadata.get('description', '')

    @property
    def default(self):
        return self.metadata.get('default', '')

    @property
    def recommended(self):
        return self.metadata.get('recommended', '')

    @property
    def danger(self):
        return self.metadata.get('danger', 'false').lower() == 'true'

