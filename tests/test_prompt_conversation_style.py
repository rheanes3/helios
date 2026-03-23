from pathlib import Path

from config_manager import ConfigManager
from aster.prompt_builder import PromptBuilder


def test_prompt_builder_instructs_direct_conversational_answers():
    project_root = Path(__file__).resolve().parents[1]
    builder = PromptBuilder(ConfigManager(root=project_root / 'config'))
    packet = builder.build_packet(
        assistant_name='Aster',
        latest_user_message="HI, I'm Robert, your user. How are you doing?",
        intent='chat',
    )
    assert 'Answer the user directly in natural conversation.' in packet.system_text
    assert '"User: ..."' in packet.system_text
