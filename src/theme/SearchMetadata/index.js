import React from 'react';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';
import SearchMetadata from '@theme-original/SearchMetadata';

export default function PublishedSearchMetadata(props) {
  const {siteConfig: {customFields: {docsVersion}}} = useDocusaurusContext();
  if (props.version !== 'current') return <SearchMetadata {...props} />;
  return (
    <SearchMetadata
      {...props}
      version={docsVersion}
      tag={props.tag?.replace(/-current$/, `-${docsVersion}`)}
    />
  );
}
