# -*- coding: utf-8 -*-

from sqlalchemy import BigInteger, Column, Integer, String, Text
from sqlalchemy.orm import declarative_base


Base = declarative_base()


class DouyinAweme(Base):
    __tablename__ = "douyin_aweme"

    id = Column(Integer, primary_key=True)
    aweme_id = Column(BigInteger, index=True, unique=True)
    aweme_type = Column(Integer)
    title = Column(Text)
    desc = Column(Text)
    create_time = Column(BigInteger, index=True)
    aweme_url = Column(Text)
    cover_url = Column(Text)
    video_download_url = Column(Text)
    music_download_url = Column(Text)
    note_download_url = Column(Text)
    source_keyword = Column(Text, default="")
    raw_data = Column(Text)

    user_id = Column(String(255))
    sec_uid = Column(String(255))
    short_user_id = Column(String(255))
    user_unique_id = Column(String(255))
    nickname = Column(Text)
    avatar = Column(Text)
    user_signature = Column(Text)
    ip_location = Column(Text)

    liked_count = Column(BigInteger)
    comment_count = Column(BigInteger)
    share_count = Column(BigInteger)
    collected_count = Column(BigInteger)

    add_ts = Column(BigInteger)
    last_modify_ts = Column(BigInteger)


class DouyinAwemeComment(Base):
    __tablename__ = "douyin_aweme_comment"

    id = Column(Integer, primary_key=True)
    comment_id = Column(BigInteger, index=True, unique=True)
    aweme_id = Column(BigInteger, index=True)
    content = Column(Text)
    create_time = Column(BigInteger)
    parent_comment_id = Column(BigInteger)
    reply_to_comment_id = Column(BigInteger)
    reply_to_user_id = Column(String(255))
    reply_to_user_nickname = Column(Text)
    sub_comment_count = Column(BigInteger)
    like_count = Column(BigInteger, default=0)
    pictures = Column(Text, default="")
    source_keyword = Column(Text, default="")
    raw_data = Column(Text)

    user_id = Column(String(255))
    sec_uid = Column(String(255))
    short_user_id = Column(String(255))
    user_unique_id = Column(String(255))
    nickname = Column(Text)
    avatar = Column(Text)
    user_signature = Column(Text)
    ip_location = Column(Text)

    add_ts = Column(BigInteger)
    last_modify_ts = Column(BigInteger)


class DyCreator(Base):
    __tablename__ = "dy_creator"

    id = Column(Integer, primary_key=True)
    user_id = Column(String(255), index=True, unique=True)
    nickname = Column(Text)
    avatar = Column(Text)
    desc = Column(Text)
    gender = Column(Text)
    ip_location = Column(Text)
    follows = Column(BigInteger)
    fans = Column(BigInteger)
    interaction = Column(BigInteger)
    videos_count = Column(BigInteger)
    raw_data = Column(Text)

    add_ts = Column(BigInteger)
    last_modify_ts = Column(BigInteger)
