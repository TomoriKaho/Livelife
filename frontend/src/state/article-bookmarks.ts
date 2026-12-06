import { reactive } from 'vue';
import { onAuthSessionChange, readAuthToken } from '../api/auth';
import { articleBookmarkDriver } from '../api/article-bookmarks';
import { createArticleBookmarks } from './article-bookmarks-core';

export const articleBookmarks = createArticleBookmarks(articleBookmarkDriver, readAuthToken);
articleBookmarks.state = reactive(articleBookmarks.state);
onAuthSessionChange(() => articleBookmarks.clear());
